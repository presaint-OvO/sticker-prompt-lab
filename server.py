"""Local review. Rejected images are read-only and never become candidates here."""
import io
import json
import os
import re
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit
from PIL import Image, ImageDraw, ImageFont, ImageOps
import store as s
import tune
import tracking
import recheck
import expression_review as er

PORT=int(os.environ.get('LAB_PORT','8792'))
TAGS=('tone','hair','clothes','age','accessory','prop','anatomy','edge','neutrality','emotion','symbol','inherited','other','')


def item(r):
    return {**{k:r[k] for k in ('id','person','kind','v','cohort','sha','evidence','parent','state','tag','reason','decided')},
            'label':s.LABELS[r['kind']]}


def state():
    with s.db() as c:
        queue=[item(r) for r in s.review_rows(c)]
        counts=dict(c.execute("SELECT state,count(*) FROM jobs WHERE active GROUP BY state"))
        errors=c.execute("SELECT count(*) FROM jobs WHERE active AND error IS NOT NULL").fetchone()[0]
        history=[item(r) for r in c.execute('SELECT * FROM jobs WHERE decided IS NOT NULL ORDER BY decided DESC,id DESC LIMIT 100')]
        failures=[dict(r) for r in c.execute("""SELECT id,person,kind,v,code,evidence,fix,cohort FROM jobs
            WHERE state='failed' ORDER BY judged DESC LIMIT 80""")]
        return dict(**s.summary(c),queue=queue,counts=counts,errors=errors,labels=s.LABELS,samples=s.sample_counts(c),
                    expression_review=review_profile(c),
                    rechecks=recheck.listing(c),
                    history=history,failures=failures,people=c.execute('SELECT count(distinct person) FROM jobs').fetchone()[0])


def review_profile(c):
    return dict(version=er.VERSION,rules=er.RULES,targets={
        k:dict(criteria=er.criteria(s.current(c,k)),
               calibration=r['rule'] if (r:=recheck.latest_rule(c,k)) else '') for k in er.CUES})


def bundle(c):
    versions={k:dict(s.current(c,k)) for k in s.LABELS}
    for k in er.CUES:
        versions[k]['criteria']=er.criteria(versions[k])
    return dict(neutral_prompt=versions['neutral']['prompt'],
                emotions={k:dict(label=s.LABELS[k],prompt=v['prompt']) for k,v in versions.items() if k!='neutral'},
                anchor_review=(s.T/'anchor-review.md').read_text(encoding='utf8'),
                expression_review=er.RULES,expression_review_version=er.VERSION,
                review_adjustments={k:r['rule'] for k in s.LABELS if (r:=recheck.latest_rule(c,k))},
                versions=versions,metrics=s.summary(c)['stats'])


def pair(row,source,result):
    # A print layout of the two existing files. No generative operations.
    board=Image.new('RGB',(1664,930),'#f0f3f4')
    pen=ImageDraw.Draw(board)
    def font(n):
        try:
            return ImageFont.truetype('msyh.ttc',n)
        except OSError:
            return ImageFont.load_default(size=n)
    pen.text((34,22),f"STICKER LAB   /   {row['person']}   /   {s.LABELS[row['kind']]}   v{row['v']}",font=font(26),fill='#192b35')
    for x,path,label in [(32,source,'输入照片'),(848,result,s.LABELS[row['kind']])]:
        pen.rounded_rectangle((x,80,x+784,880),radius=22,fill='white')
        with Image.open(path) as im:
            im=ImageOps.contain(im.convert('RGB'),(768,768),Image.Resampling.LANCZOS)
            board.paste(im,(x+392-im.width//2,480-im.height//2))
        pen.text((x+392,903),label,anchor='mm',font=font(21),fill='#263843')
    buf=io.BytesIO()
    board.save(buf,'PNG')
    return buf.getvalue()


def media(i,part):
    with s.db() as c:
        r=s.get(c,i)
        if not r or not r['active'] or not (s.approved(c,r) or
                (r['state'] in ('ready','rejected') and r['code']=='ok')):
            raise ValueError('不可查看')
        s.verify(r)
        a=s.anchor(c,r) or r
        result=s.result_path(r)
        source=s.result_path(a).parent/'input.png'
        if part=='pair':
            return pair(r,source,result)
        if part=='meta':
            info=s.read(result.parent/'recipe.json')
            return dict(credit=info['source']['author'],license=info['source']['license'],
                        url=info['source']['original_url'],prompt=info['prompt'],
                        appearance=info.get('appearance'),sha=r['sha'])
        return {'input':source,'result':result,'anchor':s.result_path(a)}[part].read_bytes()


class Handler(BaseHTTPRequestHandler):
    def reply(self,data,mime='application/json; charset=utf-8',status=200,filename=None):
        if not isinstance(data,bytes):
            data=json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Content-Security-Policy',"default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        if filename:
            self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def handle_request(self):
        host=self.headers.get('Host')
        if host not in (f'127.0.0.1:{PORT}',f'localhost:{PORT}'):
            return self.reply({},status=403)
        route=urlsplit(self.path).path
        if self.command=='POST':
            if self.headers.get('Origin')!='http://'+host or self.headers.get('Content-Type')!='application/json':
                return self.reply({},status=403)
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<10000:
                raise ValueError('请求大小错误')
            body=json.loads(self.rfile.read(size))
            if route=='/decision':
                if body.get('tag','') not in TAGS:
                    raise ValueError('分类错误')
                s.decide(int(body['id']),body['sha'],body['action'],body.get('reason',''),body.get('tag',''))
            elif route=='/recheck':
                recheck.decide(int(body['id']),body['action'],body.get('choice'),body.get('sha'),
                               body.get('direction',''))
            elif route=='/expand':
                with s.db(True) as c:
                    if 'expected' in body and body['expected']!=s.sample_counts(c)['inputs']:
                        raise ValueError('样本数已更新，请刷新后再添加。')
                    person=tune.expand(c)
                return self.reply({'added':int(bool(person)),'person':person})
            else:
                return self.reply({},status=404)
            return self.reply({'ok':True})
        if route in ('/','/app.js','/app.css','/activity.js','/activity.css','/recheck.js','/recheck.css'):
            name=route[1:] or 'index.html'
            mime={'html':'text/html','css':'text/css','js':'text/javascript'}[name.split('.')[-1]]
            return self.reply((s.ROOT/'web'/name).read_bytes(),mime+'; charset=utf-8')
        if route=='/live':
            return self.reply(tracking.dashboard())
        if route=='/history':
            return self.reply(tracking.history())
        if route=='/rechecks':
            with s.db() as c:
                return self.reply(recheck.log(c))
        if m:=re.fullmatch(r'/recheck/(\d+)',route):
            return self.reply(recheck.detail(int(m[1])))
        trace=re.fullmatch(r'/trace/(\d+)(?:/(input|anchor|result|thumb))?',route)
        if trace:
            idx,part=trace.groups()
            if not part:
                return self.reply(tracking.trace(int(idx)))
            return self.reply(tracking.picture(int(idx),part),'image/jpeg' if part=='thumb' else 'image/png')
        if route=='/state':
            return self.reply(state())
        if route=='/export':
            with s.db() as c:
                return self.reply(bundle(c),filename='sticker-templates.json')
        if route=='/reviews':
            with s.db() as c:
                return self.reply([item(r) for r in c.execute('SELECT * FROM jobs WHERE decided IS NOT NULL')],filename='reviews.json')
        m=re.fullmatch('/media/(\\d+)/(input|result|pair|anchor|meta)',route)
        if m:
            i,part=m.groups()
            data=media(int(i),part)
            if part=='meta':
                return self.reply(data)
            return self.reply(data,'image/png',filename=f'pair-{i}.png' if part=='pair' else None)
        return self.reply({},status=404)

    def do_GET(self):
        try:
            self.handle_request()
        except (KeyError,ValueError,TypeError,FileNotFoundError,AttributeError) as ex:
            self.reply({'error':str(ex)},status=409)
        except (ConnectionAbortedError,ConnectionResetError,BrokenPipeError):
            pass

    do_POST=do_GET

    def log_message(self,*args):
        pass


if __name__=='__main__':
    s.init()
    ThreadingHTTPServer(('127.0.0.1',PORT),Handler).serve_forever()
