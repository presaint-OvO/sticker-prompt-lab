"""Only the text changes. Reuse the upstream rendering code, crop, model graphs and seed."""
import json
import hashlib
import os
import re
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('LAB_DATA', ROOT / '.lab')).resolve()
QA = Path(os.environ.get('LAB_SOURCE', ROOT.parent / 'portrait-sticker-qa')).resolve()


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def render(person, kind, text, parent=None, *, expected, on_key=None):
    from generate_batch import ASSETS, comfy, draw_stage, imaging
    from renderer.storage import fingerprint, sha, write, valid
    if not re.fullmatch(r'p[0-9]{4,}', person) or kind not in ['neutral', *read(ASSETS / 'emotions.json')]:
        raise ValueError('Unknown person or expression')
    if (kind == 'neutral') != (parent is None):
        raise ValueError('An expression requires a released anchor')
    runtime = os.environ.get('STICKER_RUNTIME') or read(QA / '.work/host.json')['runtime']
    host = Path(runtime).resolve() / '.runtime/ComfyUI'
    stats = comfy.api('/system_stats', timeout=4)
    if Path(stats['system']['argv'][0]).resolve() != (host / 'main.py').resolve() or stats['devices'][0]['type'] != 'cuda':
        raise RuntimeError('Unexpected ComfyUI instance')
    meta = read(QA / f'.work/selected/{person}.json')
    src = QA / f'.work/inputs/{person}.png'
    if not valid(src, meta['sha256']):
        raise ValueError('Source checksum mismatch')
    if hashlib.sha256(text.encode('utf8')).hexdigest()!=expected or re.search(r'[{}]|p\d{4}',text.replace('{person}','')):
        raise ValueError('Expected the exact shared prompt')
    template = text
    appearance = None
    if '{person}' in text:
        if kind != 'neutral' or text.count('{person}') != 1:
            raise ValueError('Invalid template slot')
        path = QA / 'appearances' / (meta['sha256'] + '.json')
        frozen = DATA / 'descriptions' / path.name
        if not frozen.exists():
            write(frozen,read(path))
        appearance = read(frozen)
        if appearance['source_sha256'] != meta['sha256'] or not appearance['description'].strip():
            raise ValueError('Description does not match input')
        text = text.replace('{person}',appearance['description'])
    assets = {p.relative_to(ASSETS).as_posix():sha(p) for p in sorted(ASSETS.rglob('*'))
              if p.is_file() and p.suffix in ('.json', '.onnx', '.png')}
    key = fingerprint([assets, sha(Path(imaging.__file__)), meta['sha256'], kind, text, parent])
    if on_key:
        on_key(key)
    folder = DATA / 'runs' / key
    folder.mkdir(parents=True, exist_ok=True)
    if not (DATA / 'instance.json').exists():
        write(DATA / 'instance.json', {'id':uuid.uuid4().hex[:12]})
    ns = read(DATA / 'instance.json')['id']
    if not re.fullmatch('[a-f0-9]{12}', ns):
        raise ValueError('Invalid namespace')
    prefix = f'psqa/promptlab-{ns}/{key[:20]}'
    if parent is None:
        photo, ref, crop = imaging.prepare_photo(src, None, None)
        photo.save(folder / 'input.png')
        reference = folder / 'anchor_input.png'
        ref.save(reference)
    else:
        reference = DATA / 'runs' / parent['key'] / 'neutral.png'
        if not valid(reference, parent['sha']) or read(reference.parent / 'recipe.json')['person'] != person:
            raise ValueError('Released anchor changed')
        crop = None
    tile = draw_stage(host, folder, prefix, kind, reference, text, read(ASSETS / 'presentation.json'), key)
    recipe = dict(person=person, kind=kind, prompt=text, template=template, appearance=appearance,
                  template_sha256=expected,prompt_sha256=hashlib.sha256(text.encode()).hexdigest(),parent=parent, assets=assets,
                  key=key, sha=tile['output_sha256'], source=meta, crop=crop,
                  reference=tile['reference_sha256'], comfy=stats['system'].get('comfyui_version'))
    write(folder / 'recipe.json', recipe)
    return dict(key=key,sha=recipe['sha'])


sys.path.insert(0, str(QA / 'pipeline'))
