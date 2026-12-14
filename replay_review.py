"""Re-evaluate existing expression images without modifying votes or the job queue."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import random
import uuid

import agent
import expression_review as er
import store as s


def batch(ids):
    tasks=[]
    with s.db() as c:
        for i in ids:
            r=s.get(c,i)
            if not r or not r['parent'] or not r['code']:
                raise ValueError('Expected reviewed expression')
            anchor=s.get(c,r['parent'])
            paths=[s.result_path(anchor),s.result_path(r)]
            if any(s.digest(p)!=row['sha'] for p,row in zip(paths,[anchor,r])):
                raise ValueError('Result changed')
            tasks.append(dict(id=i,kind=r['kind'],label=s.LABELS[r['kind']],
                              criteria=er.CUES[r['kind']],images=[paths[0].parent/'input.png',*paths]))
    return agent.review(tasks)


def run(ids):
    path=s.DATA/f'replay-{uuid.uuid4().hex[:10]}.jsonl'
    print(path,flush=True)
    random.Random(49).shuffle(ids)
    with ThreadPoolExecutor(2) as pool, path.open('x',encoding='utf8') as out:
        work={pool.submit(batch,ids[j:j+3]):ids[j:j+3] for j in range(0,len(ids),3)}
        for job in as_completed(work):
            try:
                rows=job.result()
            except Exception as ex:
                print('retry individually',work[job],type(ex).__name__,flush=True)
                rows=[]
                for i in work[job]:
                    try:
                        rows.extend(batch([i]))
                    except Exception as err:
                        rows.append(dict(id=str(i),error=type(err).__name__))
            for result in rows:
                print(json.dumps(result,ensure_ascii=False),file=out,flush=True)
                print(result['id'],result.get('code','error'),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ids',type=int,nargs='+',help='Historical expression job IDs')
    run(parser.parse_args().ids)
