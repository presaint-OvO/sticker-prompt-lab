"""Shared expression review boundaries, separate from drawing instructions."""
from render import ROOT, read

VERSION='expression-v3'
FILE=ROOT/'templates'/'expression-review-v3.md'
RULES=FILE.read_text(encoding='utf8')
CUES=read(ROOT/'templates'/'expression-rubric.json')
EDIT="""下面是按人审结果归纳的现行表情标准。其优先级高于历史版本、旧机审和自动总结。
不得把示例、眉头高低或左右对齐、符号对齐、符号数目、相近情绪共存变成必过项。不要求遮住符号辨认。
对照人审反馈优先修正被点名的实际缺陷。表情已可用则不要顺手改脸。仅修被指出的部位，保留其余可用部分。
沿用每个目标的简洁窄嘴，不画厚唇、牙齿舌头细节或嘴下口水。眼泪仅在现有眼镜下方。每个独立符号与主体均有完整贴纸底及白边。
目标明确的视线、飞吻右侧爱心、委屈眼角悬泪与生气不笑等新画法优先。眼内无异常缺色，配饰不增删。"""


def context(kind):
    return '' if kind=='neutral' else EDIT+'\n'+CUES[kind]+'\n'


def criteria(row):
    if row['kind']=='neutral':
        return row['criteria']
    cue=CUES[row['kind']]
    if 'policy' in row.keys() and row['policy']==VERSION and row['criteria']!=cue:
        return cue+'\n补充检查（限实际缺陷）　'+row['criteria']
    return cue


def enum(*values):
    return dict(type='string',enum=list(values))


def fields():
    text=dict(type='string')
    return dict(id=text,reading=enum('clear','compatible','conflict','missing','uncertain'),
                problem=enum('none','style','tone','age','hair','accessory','clothes','prop',
                             'anatomy','edge','symbol','inherited','uncertain'),
                evidence=text,location=text,change=text,keep=text)


FORMAT="""
每组独立输出一条，按输入顺序照抄 id。evidence 用中文约40至75字对照锚点与成图，说明整体如何传情和是否存在实质缺陷。严禁从别组借特征。
reading 只评价整图传意。clear 明确，compatible 目标读得出且带有相近情绪，conflict 明显相反，missing 整图缺乏目标表达，uncertain 确实无法核实。不要因为不够典型就判冲突或存疑。
problem 只评最严重的可见质量缺陷。none 无，style 仅有容许的风格差异，tone 肤色，age 年龄，hair 发型，accessory 穿戴配饰或胡须，clothes 衣物，prop 异物，anatomy 结构、嘴形、视线或泪水位置，edge 主体或符号缺贴纸白底、断边破碎，symbol 飞吻爱心方位错误、符号遮挡或语义错误，inherited 锚点遗留，uncertain 重要质量问题无法确认。表情含义由 reading 评定。
仅当 reading 为 clear 或 compatible 且 problem 为 none 或 style，location、change、keep 均填空字符串。否则三项均必填，分别为中文具体部位、可执行的最小修改、应保留的正确特征。三项合计宜控制在90字内。确实存疑则描述需核对位置与有条件修改，不能断言有错。禁止空泛地写优化、加强、符合规范。
"""


def result(row):
    if any(row[k] not in fields()[k]['enum'] for k in ('reading','problem')):
        raise ValueError('Unknown expression assessment')
    code=row['problem']
    if code in ('none','style'):
        code={'clear':'ok','compatible':'ok','uncertain':'uncertain',
              'conflict':'emotion','missing':'emotion'}[row['reading']]
    fix=''
    if code!='ok':
        where,change,keep=(row[k].strip().rstrip('。') for k in ('location','change','keep'))
        if len(where)<2 or len(change)<6 or len(keep)<2:
            raise ValueError('Missing actionable expression repair')
        fix=f'{where}　{change}。保留{keep.removeprefix("保留")}。'
    return dict(id=row['id'],code=code,evidence=row['evidence'],fix=fix)
