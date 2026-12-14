"""Export eligible or human-approved pairs, provenance and current templates."""
import csv
from datetime import datetime
import json
from pathlib import Path
import zipfile
import server
import store as s


def export():
    folder=s.DATA/'snapshots'/datetime.now().strftime('%Y%m%d-%H%M%S')
    folder.mkdir(parents=True)
    with s.db() as c:
        results=[*s.review_rows(c),*(r for r in c.execute("SELECT * FROM jobs WHERE state='accepted' AND active") if s.approved(c,r))]
        config=server.bundle(c)
    (folder/'templates.json').write_text(json.dumps(config,ensure_ascii=False,indent=2),encoding='utf8')
    with (folder/'index.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['file','state','person','kind','version','sha256','author','license','original_url'])
        for r in results:
            name=f"{r['person']}_{r['kind']}_v{r['v']}_{r['id']}.png"
            meta=server.media(r['id'],'meta')
            (folder/name).write_bytes(server.media(r['id'],'pair'))
            writer.writerow([name,r['state'],r['person'],r['kind'],r['v'],r['sha'],meta['credit'],meta['license'],meta['url']])
    with zipfile.ZipFile(folder.with_suffix('.zip'),'w',zipfile.ZIP_DEFLATED) as z:
        for path in folder.iterdir():
            z.write(path,path.name)
    print(folder,len(results))
    return folder


if __name__=='__main__':
    export()
