"""Stable art direction shared across inputs. Each revision edits only the drawing instructions."""
import re

from render import ROOT,read

SPEC=read(ROOT/'templates'/'drawing-v3.json')
VERSION='drawing-v3'


def fixed(kind):
    lead='' if kind=='neutral' else SPEC['expression']+' '
    return lead+SPEC['mouth']+' '+SPEC['shapes'][kind]+' '+SPEC['stickers']


def compose(kind,body):
    # The anchor starts with the mapping of the two input images. Expressions
    # start with the anchor, the stable mouth shape and the special instruction.
    parts=(body.strip(),fixed(kind))
    return ' '.join(parts if kind=='neutral' else reversed(parts))


def editable(kind,prompt):
    lock=fixed(kind)
    if kind=='neutral' and prompt.endswith(' '+lock):
        return prompt[:-len(lock)-1]
    if kind!='neutral' and prompt.startswith(lock+' '):
        return prompt[len(lock)+1:]
    return prompt


def check(kind,body):
    if fixed(kind) in body:
        raise ValueError('请只返回可编辑的部分，不要重复固定段落')
    if re.search(r'\b(teeth|tooth|tongue|drool\w*|saliva|dental|grin|lipstick|(?:broad|wide|large|huge|thick|plump)\s+(?:open\s+)?(?:smile|mouth|lips?))\b',body,re.I):
        raise ValueError('嘴形由固定段落定义，请删去口腔细节、宽嘴或口水相关词')
    conflicts={
        'angry':r'smil\w*|smirk\w*|wrinkl\w*|creas\w*|furrow\w*',
        'kissing':r'(?:left|both sides|either side|either or both sides)',
        'upset':r'tear\s*(?:trail|stream|streak|track)\w*|flow\w*|runn?ing|drip\w*',
        'thinking':r'(?:gaze|look\w*|eyes?|pupils?)\s+(?:straight|forward|down\w*)'
    }
    if kind in conflicts and re.search(r'\b(?:'+conflicts[kind]+r')\b',body,re.I):
        raise ValueError('表情动作与人工确定的固定画法冲突，请删去相反指令')
