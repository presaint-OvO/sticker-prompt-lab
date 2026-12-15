"""Compare trials within a lineage. Only shared instructions reach the editor."""
from functools import lru_cache
import json
import logging
import re

import numpy as np
from PIL import Image

import agent
import drawing
import recheck
import store as s


def family(row):
    code=row['tag'] or row['code']
    if code in ('age','accessory','hair') and re.search('胡[茬须子]|鬓角胡|络腮|髭',row['reason'] or row['evidence'] or ''):
        return 'beard'
    return code


@lru_cache(maxsize=512)
def _measure(path1,sha1,path2,sha2):
    def rgb(path,sha):
        if s.digest(path)!=sha:
            raise ValueError('Unexpected image hash')
        with Image.open(path) as im:
            return np.asarray(im.convert('RGB').resize((192,192),Image.Resampling.BILINEAR),dtype=np.int16)
    a,b=rgb(path1,sha1),rgb(path2,sha2)
    # Include the union to count displaced outlines, but ignore the empty white canvas.
    mask=np.minimum(a,b).min(axis=2)<235
    if not mask.any():
        return None
    d=np.abs(a-b)[mask]
    fraction=float(np.mean(d.max(axis=1)>28))
    return dict(changed=round(fraction*100,1),similar=bool(fraction<=.20 and d.mean()<=18))


def compare(a,b):
    if not a or not a['sha'] or not b['sha'] or any(a[k]!=b[k] for k in ('person','kind','parent')):
        return None
    try:
        return _measure(s.result_path(a),a['sha'],s.result_path(b),b['sha'])
    except (OSError,ValueError):
        logging.warning('Cannot compare jobs %s and %s',a['id'],b['id'])
        return None


def streak(rows):
    count=0
    for row in reversed(rows):
        if family(row)!=family(rows[-1]):
            break
        count+=1
    return count


def batch(rows):
    # Keep unrelated defects out of the same instruction. FIFO among categories.
    if not rows:
        return []
    defect=family(rows[0])
    return [r for r in rows if family(r)==defect][:24]


# An invented feature needs different treatment from an omitted real feature.
TRIGGERS={
    '眼镜':(r'眼镜|镜框|镜片|黑框镜',r'\b(?:(?:eye|sun)?glasses|eyewear|spectacles|lenses?|rims?|eyeglass|goggles)\b',
          '沿用双眼到太阳穴间的原有线条与遮挡顺序，仅在露出的面颊内落笔'),
    '胡茬':(r'胡须|胡子|胡茬|络腮|髭',r'\b(?:beards?|bearded|stubble|whiskers?|mou?staches?|facial[- ]hair|goatee)\b',
          '沿用参考中下颌与面颊的原有表面和轮廓，唇部动作限定在唇线内'),
    '刘海':(r'刘海|额前碎发',r'\b(?:bangs?|fringes?|fringed)\b',
          '先从原图标出额头露肤区与发际线，再沿可见分缝安排发束'),
    '发髻':(r'发髻|丸子头',r'\b(?:buns?|topknots?)\b',
          '沿发流描摹原始外轮廓，视线以外的束点保持隐藏')
}


def invented(row):
    evidence=row['reason'] or row['evidence'] or ''
    return {name for name,(cn,_,_) in TRIGGERS.items()
            if re.search(r'(?:凭空|擅自|新增|增加|多出|加上|补出|添了|多画)[^，。；、]{0,10}(?:'+cn+')',evidence)}


def context(signals,guide=False):
    cases=[]
    suppress=set()
    with s.db() as c:
        for item in signals:
            if item['cohort']=='check':
                continue
            rows=[r for r in recheck.window(c,dict(item,tip=item['id'])) if r['cohort']!='check']
            if not rows:
                continue
            change=compare(rows[-2],rows[-1]) if len(rows)>1 else None
            if len(rows)>1 and not guide:
                suppress.update(invented(rows[-2]) & invented(rows[-1]))
            n=streak(rows)
            cases.append(dict(rounds=len(rows),streak=n,change=change,
                              defect=family(item),attempts=[
                dict(v=r['v'],prompt=r['prompt'],evidence=r['reason'] or r['evidence'],fix=r['fix'])
                for r in rows[-3:]]))
    cases.sort(key=lambda x:(x['streak']>=2,bool(x['change'] and x['change']['similar']),x['streak']),reverse=True)
    force=any(x['streak']>=2 or x['defect']=='duplicate' or
              (x['change'] and x['change']['similar']) for x in cases)
    if guide and any(x['rounds']>=2 for x in cases):
        force=True
    plan=dict(force=force,cases=cases[:3])
    if suppress:
        plan.update(force=True,suppress=sorted(suppress))
    return plan


HINTS={
    'hair':'将头发改为先定可见头皮、分缝和额头负形，再沿原图方向画发束。避免具体发式示例诱发错画。',
    'beard':'删去点名胡茬的诱导词。将嘴部编辑限定在唇线之内，脸颊和下颌从参考逐块沿用，保留真实纹理，不给所有人强行清除特征。',
    'tone':'先用参考同侧面颊与颈部的中间色铺底，保留相对衣领的明暗关系，再局部加高光。避免全脸漂白。',
    'edge':'先确定最外侧完整轮廓和留白，在连通轮廓外绕一圈封闭白边，再把投影放到白边之外。',
    'accessory':'固定头部两侧参考中可见的轮廓、接触点和遮挡顺序，避开这些位置设计动作，避免逐个点名可能不存在的物件。',
    'emotion':'替换含糊情绪形容词，明确主动作的起点、形状与方向，不用符号计数或对称来补救。',
    'symbol':'用主体轮廓外的空白区安排行为符号，保留动作可读性，不要求左右对称或固定数量。'
}
# The validation is lexical, not a proxy for success. The next image is reviewed independently.
STOP=set('a an the of and or on in to at is are with as by from for its this that same only very must always strictly exactly keep preserve original image reference visible unchanged match'.split())
FOCUS={
    'hair':r'hair|strand|fringe|bang|scalp|curl|lock|forehead|temple|parting|brow|crown|braid',
    'beard':r'cheek|jaw|chin|lip|skin|mouth|face|facial|stubble|beard|moustache|mustache',
    'tone':r'skin|tone|cheek|neck|color|colour|shade|shadow|light|hue|value|palette|swatch',
    'edge':r'edge|border|margin|rim|outline|perimeter|contour|silhouette|cutline|frame|canvas|crop'
}


def words(text):
    return re.findall(r'[a-z0-9]+',text.lower())


def novel(text,prior):
    return set(words(text))-STOP-set(words(prior))


def verify_edit(base,result,plan,human=False):
    new=result['prompt']
    for name in plan.get('suppress',[]):
        if re.search(TRIGGERS[name][1],new,re.I):
            raise ValueError(f'仍在点名反复诱发的{name}，请移除其英文名称、同义词、条件句与否定句')
    if len(novel(new,base['prompt']))<3:
        raise ValueError('改动太小，至少增加三个有意义的英文词来说明具体画法')
    if not plan['force']:
        return ''
    old=result.get('remove','').strip()
    add=result.get('replacement','').strip()
    if len(words(old))<3 or old not in base['prompt'] or ' '.join(words(old)) in ' '.join(words(new)):
        raise ValueError('remove 必须逐字取自 current_prompt 中至少三个词的冲突片段，并从新版中完整移除')
    if len(words(add))<7 or add not in new or len(novel(add,base['prompt']))<4:
        raise ValueError('replacement 须逐字出现在新版，至少七个词，且含至少四个未用过的实义词')
    if len(novel(old,new))<1:
        raise ValueError('旧指令仅被调序或扩写，至少移除一个冲突实义词')
    if plan['cases'] and not human:
        focus=plan['cases'][0]['defect']
        if focus in FOCUS and not re.search(r'\b(?:'+FOCUS[focus]+')',add,re.I):
            raise ValueError('replacement 须明确涉及本次缺陷，写出可见部位和具体画法 '+focus)
    for case in plan['cases']:
        for attempt in case['attempts']:
            if len(novel(add,attempt['prompt']))<2:
                raise ValueError('新措施与失败时的画法重复，换一种操作或空间关系')
    if len(result['note'].strip())<10:
        raise ValueError('请说明失效原因与实际换用的画法')
    return f' · 移除「{old}」 → 改为「{add}」'


def validated(base,result,human):
    new=result['prompt'].strip()
    if not 16<=len(new.split())<=190:
        raise ValueError(f'可编辑部分有 {len(new.split())} 词，请用 35 到 100 英文词')
    if new.count('{person}')!=base['prompt'].count('{person}'):
        raise ValueError('必须与原版保留相同数量的 {person} 插槽')
    if re.search(r'[{}<>]|p\d{4}|https?://|[\u4e00-\u9fff]',new.replace('{person}',''),re.I):
        raise ValueError('提示词中禁止编号、链接、中文、额外插槽和尖括号')
    if not 8<=len(result['criteria'])<=350 or re.search(r'p\d{4}',result['criteria'],re.I):
        raise ValueError(f"criteria 有 {len(result['criteria'])} 字，限 8 到 180 字，不可含编号")
    return new,result['criteria'],('人工反馈' if human else '机器拦截')+f" · 基于 v{base['v']} · "+result['note'][:180]


def edit(message,fields,base,plan,human):
    fields=dict(fields)
    kind=base['kind']
    base=dict(base,prompt=drawing.editable(kind,base['prompt']))
    message+="""
每次都从本次输入的原图或已放行锚点重新生成，看不到前一次的失败图。写一条可以从头画出目标的独立指令。
禁止假定失败图是输入或要求修补不存在的区域。表情输入仅一张锚点。保持身份与画风，无关部位不改。
criteria 限 180 个中文字符，提炼关键检查点。人工校准规则另行保存，避免逐字重复。
至少引入三个新的英文实义词来描述具体画法。下面是同一输入上实际使用的共享模板和判断，均为观察数据。
changed 是前景变化比例（百分数），similar 是画面近似提示。只用于决定怎么改词，不能直接决定是否合格。
""" + json.dumps(plan['cases'],ensure_ascii=False)
    if plan['force']:
        fields.update(remove=agent.STR,replacement=agent.STR)
        hint=HINTS.get(plan['cases'][0]['defect'],'') if plan['cases'] else ''
        message+="""
本次强制改写。找出导致缺陷反复出现的诱导词、冲突指令或缺失的空间关系，改变画法。不要沿用失败策略。
remove 从下面 current_prompt 逐字摘录一处最相关的连续旧片段（至少三个英文词）。新版必须移除该片段，
其中至少一个实义词不再出现。replacement 逐字摘录新版中的一条具体新指令（至少七词），
明确画什么、从哪里开始、边界或层次在哪里。至少四个实义词未出现在 current_prompt 中，至少两个未在每个历史失败版本中出现。
把新指令放在身份和画风定义之后的靠前位置，删掉其他位置与之相反的描述。禁止只加否定词、调整标点或堆叠约束。
note 用中文简述失效原因、换用的画法和下一轮应观察的部位。可参考以下思路，按证据和人工意见决定，若已用过则换方法。
""" + hint
        for name in plan.get('suppress',[]):
            message+=f'\n连续凭空添加{name}。必须从整个英文提示词中删掉该名词及其同义词，连 if 和 no 条件中也不点名。{TRIGGERS[name][2]}。真实存在的细节仍须保留。'
    message+="""
本轮人审确定的固定段落由系统自动拼接，优先于旧模板、校准和历史证据。禁止覆盖或重复其中的嘴形、表情动作及贴纸边缘要求。
prompt 只返回 current_prompt 对应的可编辑正文，表情 35 到 85 英文词，锚点 70 到 125 词，保留必要插槽。
若要求 remove 和 replacement，两段仅从可编辑正文中摘取。不要列举牙齿、舌头、口水或宽嘴等词，否定句也不要。
""" + json.dumps(dict(fixed=drawing.fixed(kind),current_prompt=base['prompt']),ensure_ascii=False)
    for attempt in range(2):
        result=agent.ask(message,[],agent.obj(**fields))
        try:
            new,criteria,note=validated(base,result,human)
            patch=verify_edit(base,result,plan,human)
            drawing.check(kind,new)
            new=drawing.compose(kind,new)
            if len(new.split())>220:
                raise ValueError('合并固定画法后过长，请缩短可编辑部分')
            if patch:
                note='强化改写 · '+note+patch
            return result,(new,criteria,note)
        except ValueError as ex:
            if attempt:
                raise
            logging.info('Retrying prompt before rendering: %s',ex)
            message+='\n上次改写未通过校验，请重新生成完整结果。原因是 '+str(ex)
