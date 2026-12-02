"""Reusable LayoutBank native-outline intake and measured artwork fitting.

The embedded manifest is data, never executable instructions. Original glyph
outlines, chart geometry, display strings and full-precision records are locked.
"""
from __future__ import annotations
import argparse
import base64
from collections import Counter
from copy import deepcopy
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import sys
import zipfile

import numpy as np
from PIL import Image,ImageChops
from scipy.optimize import milp,Bounds,LinearConstraint
from scipy.sparse import coo_matrix

HERE=Path(__file__).resolve().parent
WORKSPACE=HERE.parents[2]
MODULES=WORKSPACE/'engine/experiments/generalized_template_fit'
ORIGINAL=HERE.parent/'automatic_decoration'
sys.path.insert(0,str(ORIGINAL))
sys.path.insert(0,str(HERE))
sys.path.insert(0,str(MODULES))
import engine as e


class InputContractError(ValueError):
    """A reproducible unsupported/invalid input, never a request to guess facts."""
    def __init__(self,message,code='invalid_native_contract'):
        super().__init__(message);self.code=code


def _policy(value=None):
    return deepcopy(value) if isinstance(value,dict) else e.read(Path(value) if value else MODULES/'standard_policy.json')


def compact(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')


def save(path,value):
    Path(path).write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')


def local_groups(root):
    pairs=[(n.get('data-content-id'),n) for n in root.iter() if n.get('data-content-id')]
    if len({key for key,_ in pairs})!=len(pairs):raise InputContractError('Native component IDs must be unique.')
    return dict(pairs)


def visible_lines(group):
    return [n.get('data-text') for n in group.iter() if n.get('data-text') is not None]


def _canonical_heading_line_count(lines,heading,body=None):
    """Bind an exact canonical heading across any number of exported lines.

    Only whitespace introduced by line wrapping is normalized. Neither heading
    nor body may acquire, lose or substitute a word, number or punctuation mark.
    """
    heading=e.norm(heading or '')
    expected_body=e.norm(body) if body is not None else None
    matches=[]
    if heading:
        for count in range(1,len(lines)+1):
            if e.norm(' '.join(lines[:count]))!=heading:continue
            if expected_body is None or e.norm(' '.join(lines[count:]))==expected_body:matches.append(count)
    if len(matches)==1:return matches[0]
    if not matches and expected_body is not None and e.norm(' '.join(lines))==expected_body:return 0
    if len(matches)>1:raise InputContractError('Native heading/body line boundary is ambiguous.','ambiguous_native_text_binding')
    raise InputContractError('Native prose differs from the canonical manifest.','native_canonical_text_mismatch')


def check_svg(root):
    identifiers=[n.get('id') for n in root.iter() if n.get('id')]
    if len(identifiers)!=len(set(identifiers)):raise ValueError('SVG IDs must be unique.')
    def external_css(value):
        return any(not match[2].strip().startswith('#') or match[2].strip()[1:] not in identifiers
                   for match in re.finditer(r'url\(\s*([\"\']?)(.*?)\1\s*\)',value,re.I))
    for node in root.iter():
        if e.tag(node) in {'script','foreignObject','animate','set'}:
            raise ValueError('This direct outlined source must not contain executable or external media.')
        for key,value in node.attrib.items():
            if key.lower().startswith('on'):raise ValueError('SVG event attributes are unsupported.')
            if key.split('}')[-1]=='href':
                if value.startswith('#') and value[1:] in identifiers:continue
                if e.tag(node)=='image' and re.fullmatch(r'data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=\s]+',value):
                    try:
                        import io
                        payload=base64.b64decode(re.sub(r'\s+','',value.split(',',1)[1]),validate=True)
                        if len(payload)>20_000_000:raise ValueError('Embedded image is too large.')
                        with Image.open(io.BytesIO(payload)) as picture:
                            if picture.width*picture.height>32_000_000:raise ValueError('Embedded image pixel count is too large.')
                            picture.verify()
                    except Exception as error:raise InputContractError('Invalid embedded raster image: '+str(error)) from error
                    continue
                raise InputContractError('Only existing internal references or embedded raster images are supported.','external_svg_resource')
            if external_css(value):raise InputContractError('External SVG paint resources are unsupported.','external_svg_resource')
        if e.tag(node)=='style' and (re.search(r'@import|expression\(',node.text or '',re.I) or external_css(node.text or '')):
            raise InputContractError('External or executable CSS is unsupported.','external_svg_resource')


def packet_metadata(root):
    rows=[n for n in root if e.tag(n)=='metadata' and n.get('id')=='riskscribe-manifest']
    if len(rows)!=1:raise ValueError('Exactly one embedded RiskScribe manifest is required.')
    packet=json.loads(rows[0].text)
    manifest,layout=packet['manifest'],packet['layout']
    if e.sha(compact(manifest))!=packet['content_hash']:raise ValueError('Embedded content hash mismatch.')
    if layout['content_sha256']!=packet['content_hash']:raise ValueError('Layout and content disagree.')
    if e.sha(compact({k:v for k,v in layout.items() if k!='layout_sha256'}))!=layout['layout_sha256']:
        raise ValueError('Embedded layout hash mismatch.')
    if e.sha(compact({k:v for k,v in manifest.items() if k!='content_manifest_sha256'}))!=manifest['content_manifest_sha256']:
        raise ValueError('Content manifest hash mismatch.')
    for content in manifest['content']:
        if content['kind']=='chart':
            if e.sha(compact(content['table']))!=content['table_sha256']:raise ValueError('Canonical table hash mismatch.')
            if not isinstance(content['table'].get('rows'),list):raise InputContractError('Canonical chart rows must be a list.')
    return packet


_NON_PAINTED_TAGS={'defs','title','desc','metadata','style'}
_FRAME_ATTRIBUTES={'x','y','width','height','rx','ry','fill','stroke','stroke-width',
                   'fill-opacity','stroke-opacity','opacity','stroke-linejoin',
                   'stroke-linecap','stroke-dasharray','stroke-dashoffset',
                   'vector-effect','paint-order'}


def _full_card_signature(group,box):
    """Recognize an unbound, rounded first-child frame, never an arbitrary rect.

    The signature alone is not proof: chart callers must also find this exact
    paint/corner signature on canonical text-only cards in the same document.
    """
    children=[node for node in group if e.tag(node) not in _NON_PAINTED_TAGS]
    if not children or e.tag(children[0])!='rect':return None
    node=children[0]
    if set(node.attrib)-_FRAME_ATTRIBUTES:return None
    try:
        x,y,w,h=[float(node.get(key,'0')) for key in ('x','y','width','height')]
        radius=max(float(node.get('rx','0')),float(node.get('ry','0')))
        opacity=min(float(node.get(key,'1')) for key in ('opacity','fill-opacity','stroke-opacity'))
        stroke_width=float(node.get('stroke-width','1'))
    except ValueError:return None
    if (not all(math.isfinite(value) for value in (x,y,w,h,radius,opacity,stroke_width)) or
        x!=0 or y!=0 or abs(w-box[2])>.01 or abs(h-box[3])>.01 or radius<=0 or opacity<=0 or stroke_width<=0):return None
    from PIL import ImageColor
    try:
        # CSS resource/inherited paints cannot certify a solid native card.
        for key in ('fill','stroke'):
            color=ImageColor.getcolor(node.get(key,''),'RGBA')
            if not color[3]:return None
    except ValueError:return None
    signature=tuple(sorted((key,value) for key,value in node.attrib.items() if key not in {'x','y','width','height'}))
    return node,signature


def _text_card_only(group,frame):
    """All remaining painted descendants must belong to accessible text."""
    def visit(node,in_text=False):
        if node is frame or e.tag(node) in _NON_PAINTED_TAGS:return True
        in_text=in_text or node.get('data-text') is not None
        if e.tag(node)!='g' and not in_text:return False
        return all(visit(child,in_text) for child in node)
    return visit(group) and bool(visible_lines(group))


def _frame_context(root,packet=None):
    packet=packet or packet_metadata(root)
    groups=local_groups(root);boxes=packet['layout']['boxes'];records={c['id']:c for c in packet['manifest']['content']}
    signatures=set()
    for identity,content in records.items():
        if content['kind']!='text' or identity not in groups or identity not in boxes:continue
        group=groups[identity];candidate=_full_card_signature(group,boxes[identity])
        if candidate is None or not _text_card_only(group,candidate[0]):continue
        try:_canonical_heading_line_count(visible_lines(group),content.get('title'),content['text'])
        except (InputContractError,KeyError):continue
        signatures.add(candidate[1])
    return dict(signatures=signatures,records=records,boxes=boxes)


def _chart_frame_witness(group,frame,chart):
    """Require independent native data marks before removing a chart's frame.

    Unknown/area charts and ambiguous bar families keep their complete source.
    This test never classifies data by its paint color.
    """
    from quantitative_marks import bind_quantitative
    proof=bind_quantitative(group,chart)
    # Complete canonical geometry must be proved independently of the wrapper;
    # a rectangle selected as a quantitative mark can never be a removable card.
    return bool(proof['passed'] and frame not in proof['nodes'])


def certified_nondata_frame_nodes(root,group,box,chart=None,*,frame_context=None):
    """Return only proven non-data chart frames as original Element objects.

    Full box coverage is insufficient. The canonical chart binding, same-SVG
    text-card paint/corner signature, and independent data-family witness must
    all agree. An id, data binding, effect, unsupported chart kind or ambiguous
    family conservatively preserves the rectangle.
    """
    context=frame_context or _frame_context(root)
    content=context['records'].get(group.get('data-content-id'))
    if not content or content['kind']!='chart':return ()
    if list(context['boxes'].get(content['id'],[]))!=list(box):return ()
    candidate=_full_card_signature(group,box)
    if candidate is None or candidate[1] not in context['signatures']:return ()
    node=candidate[0]
    return (node,) if _chart_frame_witness(group,node,content) else ()


def content_native(root,group,box,remove_container=True,*,chart=None,frame_context=None):
    """Retain glyphs/data paths; omit only a full-area non-data card rectangle."""
    certified=certified_nondata_frame_nodes(root,group,box,chart,frame_context=frame_context) if remove_container and chart else ()
    certified_indices={i for i,node in enumerate(group) if node in certified}
    copy=deepcopy(group)
    removed=[]
    for index,node in enumerate(list(copy)):
        if e.tag(node)!='rect':continue
        try:x,y,w,h=[float(node.get(k,'0')) for k in ('x','y','width','height')]
        except ValueError:continue
        if remove_container and (index in certified_indices if chart else
            x==y==0 and abs(w-box[2])<.01 and abs(h-box[3])<.01):
            removed.append(dict(node.attrib));copy.remove(node)
    native=e.canvas(int(float(root.get('width'))),int(float(root.get('height'))))
    for node in root:
        if e.tag(node)=='defs':native.append(deepcopy(node))
    parents={child:parent for parent in root.iter() for child in parent}
    ancestor=parents.get(group)
    while ancestor is not None and ancestor is not root:
        wrapper=e.el('g',{k:v for k,v in ancestor.attrib.items() if k not in {'id','data-content-id'}})
        wrapper.append(copy);copy=wrapper;ancestor=parents.get(ancestor)
    native.append(copy)
    return native,removed


def _source(path,layout_path=None):
    path=Path(path).resolve();root=e.SafeET.fromstring(path.read_bytes());check_svg(root)
    packet=packet_metadata(root);manifest,layout=packet['manifest'],packet['layout']
    if layout_path and e.read(layout_path)!=layout:raise ValueError('External and embedded layout differ.')
    width,height=int(float(root.get('width'))),int(float(root.get('height')))
    if min(width,height)<=0 or max(width,height)>16000 or width*height>32_000_000:
        raise InputContractError('Native canvas exceeds the measured renderer capacity.','native_canvas_capacity')
    if [width,height]!=[manifest['canvas']['width'],manifest['canvas']['height']]:raise ValueError('Canvas mismatch.')
    groups=local_groups(root);boxes=layout['boxes']
    if set(groups)!=set(boxes):raise ValueError('Every declared block must have exactly one native group.')
    records={n['id']:n for n in manifest['content']}
    frame_context=_frame_context(root,packet)
    components=[];audit=[];plan=[]
    for identity,box in boxes.items():
        if len(box)!=4 or min(box[2:])<=0 or min(box[:2])<0 or box[0]+box[2]>width or box[1]+box[3]>height:
            raise ValueError('A content box is invalid or outside the canvas.')
        original=groups[identity];lines=visible_lines(original)
        content=records.get(identity);chart=None
        if content and content['kind']=='chart':
            role='chart';paragraphs=[dict(id=f'{identity}:heading',text=content['title'])] if content.get('title') else []
            chart_kind=content.get('chart_type','native')
            horizontal=chart_kind=='bar' and content.get('encoding',{}).get('orientation')=='horizontal'
            chart=dict(kind='horizontal-bar' if horizontal else chart_kind,records=deepcopy(content['table']['rows']),labels=lines,
                encoding=deepcopy(content['encoding']),table_sha256=content['table_sha256'],
                original_display_strings=lines,native_chart_geometry_preserved=True,
                native_reflow_kind='horizontal-bar' if horizontal else 'frozen')
        elif content and content['kind'] in {'image','media','map'}:
            role='media';paragraphs=[dict(id=f'{identity}:caption:{i}',text=text) for i,text in enumerate(lines)]
        elif content and content['kind']=='text':
            declared_role=str(content.get('role','body')).lower()
            role={'headline':'title','title':'title','hero':'kpi','kpi':'kpi','statistic':'kpi',
                  'source':'source','footer':'source','footnote':'source'}.get(declared_role,'body')
            heading=content.get('title')
            heading_count=_canonical_heading_line_count(lines,heading,content['text'])
            paragraphs=([dict(id=f'{identity}:heading',text=heading)] if heading_count else [])+[dict(id=f'{identity}:body',text=content['text'])]
        elif identity in manifest.get('story_roles',{}).get('source',[]) or (manifest.get('source_footer') and e.norm(' '.join(lines))==e.norm(manifest['source_footer'])):
            role='source';paragraphs=[dict(id=f'{identity}:source',text=manifest['source_footer'])]
            if e.norm(' '.join(lines))!=e.norm(manifest['source_footer']):raise ValueError('Source wording differs.')
        elif identity in manifest.get('story_roles',{}).get('hook_situation',[]) or (lines and lines[0]==manifest.get('title')):
            role='title';paragraphs=[dict(id=f'{identity}:line:{i}',text=text) for i,text in enumerate(lines)]
            if not _canonical_heading_line_count(lines,manifest['title']):raise ValueError('Native title differs from manifest.')
        else:raise InputContractError('Unbound native block: '+identity,'unbound_native_component')
        if not lines and role!='media':raise InputContractError('Informative text/chart groups require accessible original display strings.','missing_accessible_text')
        native,removed=content_native(root,original,box,remove_container=(role in {'body','title','source','kpi','chart'}),
            chart=chart,frame_context=frame_context)
        rgba=e.raster(native,width,height);bounds=rgba.getchannel('A').getbbox()
        if bounds is None:raise ValueError('A native content group is empty.')
        x,y,right,bottom=bounds
        # Raster antialiasing can extend at most one edge pixel.
        if x<box[0]-1 or y<box[1]-1 or right>box[0]+box[2]+1 or bottom>box[1]+box[3]+1:
            raise ValueError('Native ink overflows its declared layout box: '+identity)
        component=e.Component(identity,role,list(box),paragraphs,native,chart=chart,native_box=list(box))
        component.body_heading_count=heading_count if content and content['kind']=='text' else 0
        component.canonical_title_text=manifest['title'] if role=='title' else None
        component.native_flat=original in list(root)
        if chart and not component.native_flat:chart['native_reflow_kind']='frozen'
        if chart and chart['native_reflow_kind']=='horizontal-bar':
            bars=[n for n in _original_group(component) if e.tag(n)=='rect']
            values=[row.get(chart['encoding'].get('y')) for row in chart['records']]
            if (len(bars)!=len(values) or not values or not all(isinstance(v,(int,float)) and math.isfinite(v) and v>=0 for v in values) or
                not max(values) or not all(float(n.get('width','0'))>=0 for n in bars)):
                chart['native_reflow_kind']='frozen'
            else:
                widths=np.array([float(n.get('width')) for n in bars])
                if not widths.max() or not np.allclose(widths/widths.max(),np.array(values)/max(values),rtol=0,atol=1e-7):
                    chart['native_reflow_kind']='frozen'
        components.append(component)
        plan.append(dict(component_id=identity,box=list(box),allowed_envelope=list(box)))
        audit.append(dict(component_id=identity,role=role,box=box,actual_ink_bbox=[x,y,right-x,bottom-y],
            original_display_strings=lines,removed_non_data_card_rectangles=removed,
            native_content_sha256=e.sha(e.raw(native)),inside_original_box=True))
    for i,one in enumerate(plan):
        ax,ay,aw,ah=one['box']
        for two in plan[i+1:]:
            bx,by,bw,bh=two['box']
            if min(ax+aw,bx+bw)>max(ax,bx) and min(ay+ah,by+bh)>max(ay,by):raise ValueError('Original block boxes collide.')
    source=e.Source(path,e.sha(path.read_bytes()),width,height,components,e.sha(compact(manifest)),
        scaffold_hash=e.sha(compact(layout)),source_checks=['Embedded content/layout/table hashes verified; outlined native geometry retained.'])
    source.layout_relations=_layout_relations(components,manifest.get('relationships',{}))
    return source,plan,packet,audit


def load_source(output):
    output=Path(output).resolve()
    source,plan,packet,audit=_source(output/'inputs/infographic.svg',output/'inputs/layout.json')
    return source,plan


load_prepared_source=load_source


def prepare_packet(input_svg,output_dir,layout_path=None,policy=None):
    """Create a reusable source packet from an explicit manifest-bearing SVG."""
    output=Path(output_dir).resolve();inputs=output/'inputs';inputs.mkdir(parents=True,exist_ok=True)
    input_svg=Path(input_svg).resolve()
    source,plan,packet,audit=_source(input_svg,layout_path)
    destination=inputs/'infographic.svg';payload=input_svg.read_bytes()
    if destination.exists() and destination.read_bytes()!=payload:raise FileExistsError('Existing job input changed.')
    destination.write_bytes(payload)
    layout=packet['layout'];layout_bytes=json.dumps(layout,indent=2,ensure_ascii=False)+'\n'
    layout_destination=inputs/'layout.json'
    if layout_destination.exists() and e.read(layout_destination)!=layout:raise FileExistsError('Existing job layout changed.')
    layout_destination.write_text(layout_bytes,encoding='utf-8')
    return _prepare_outputs(output,source,plan,packet,audit)


def prepare(archive,output):
    output=Path(output).resolve();inputs=output/'inputs';inputs.mkdir(parents=True,exist_ok=True)
    required={'infographic.svg','layout.json','verification.json','preview.png'}
    found={}
    with zipfile.ZipFile(archive) as zipped:
        for row in zipped.infolist():
            name=PurePosixPath(row.filename)
            if row.is_dir() or '__MACOSX' in name.parts:continue
            if name.is_absolute() or '..' in name.parts or '\\' in row.filename:raise ValueError('Unsafe ZIP path.')
            if name.name not in required:raise ValueError('Unexpected packet member: '+row.filename)
            if name.name in found or row.file_size>20_000_000:raise ValueError('Duplicate or oversized packet asset.')
            found[name.name]=zipped.read(row)
    if set(found)!=required:raise ValueError('Incomplete LayoutBank packet.')
    for name,data in found.items():
        path=inputs/name
        if path.exists() and path.read_bytes()!=data:raise ValueError('Existing input differs; select a fresh output.')
        path.write_bytes(data)
    result=prepare_packet(inputs/'infographic.svg',output,inputs/'layout.json')
    result['archive_sha256']=e.sha(Path(archive).read_bytes())
    return result


def _prepare_outputs(output,source,plan,packet,audit):
    inputs=output/'inputs'
    save(output/'canonical_manifest.json',packet['manifest']);save(output/'structural_layout.json',packet['layout'])
    save(output/'source_geometry_audit.json',dict(status='passed',components=audit,canvas=[source.width,source.height],
        canonical_records=sum(len(c.chart['records']) for c in source.components if c.chart),
        source_svg_sha256=source.digest,
        source_bytes_unchanged=True,original_chart_geometry_and_display_strings_preserved=True,
        text_outlines_preserved=True,native_chart_types=[c.chart['kind'] for c in source.components if c.chart]))
    blueprint=output/'blueprint';blueprint.mkdir(exist_ok=True)
    (blueprint/'layout_blueprint.svg').write_bytes((inputs/'infographic.svg').read_bytes())
    e.raster(e.SafeET.fromstring((inputs/'infographic.svg').read_bytes()),source.width,source.height).convert('RGB').save(blueprint/'layout_blueprint.png')
    save(blueprint/'preflight_plan.json',plan)
    save(blueprint/'validation_report.json',dict(status='passed',canvas=[source.width,source.height],
        original_native_ink_inside_declared_boxes=True,zero_box_collisions=True,all_canonical_content_present=True,
        method='Measure complete immutable native outlined groups against supplied feasible boxes; no text reconstruction.'))
    import art_direction
    context=art_direction.build_context(source,plan,blueprint/'layout_blueprint.png')
    save(output/'art_direction_context.json',context)
    return dict(status='prepared',output=str(output),blueprint=str(blueprint/'layout_blueprint.png'),
        component_count=len(source.components),record_count=sum(len(c.chart['records']) for c in source.components if c.chart))


def _original_group(component):
    return next(deepcopy(n) for n in component.native if e.tag(n) not in {'defs','style','metadata','title','desc'})


def _text_only(group):
    result=deepcopy(group)
    def clean(parent,in_text=False):
        in_text=in_text or parent.get('data-text') is not None
        for node in list(parent):
            if not in_text and e.tag(node) not in {'g'}:parent.remove(node)
            else:clean(node,in_text)
    clean(result);return result


def _local_svg(source,component,group,ink_box,scale,pad=2):
    x,y,w,h=ink_box;cw,ch=math.ceil(w*scale)+2*pad,math.ceil(h*scale)+2*pad
    root=e.canvas(cw,ch)
    for node in component.native:
        if e.tag(node)=='defs':root.append(deepcopy(node))
    wrapper=e.el('g',{'transform':f'translate({pad-x*scale} {pad-y*scale}) scale({scale})'})
    wrapper.append(deepcopy(group));root.append(wrapper)
    return root,cw,ch


def _rgb(value):return np.array([int(value[i:i+2],16) for i in (1,3,5)],dtype=float)
def _hex(rgb):return '#'+''.join(f'{int(v):02X}' for v in np.clip(np.rint(rgb),0,255))


def _contrast_samples(background,alpha,color,threshold=245):
    selected=alpha>=threshold
    if not selected.any():return dict(passed=False,fraction=0.,pixels=0,minimum=None)
    colors=background[selected].astype(float);a=alpha[selected,None].astype(float)/255.
    painted=np.rint(colors*(1-a)+colors*_rgb(color)/255.*a)
    before=e.light(colors);after=e.light(painted)
    ratios=(np.maximum(before,after)+.05)/(np.minimum(before,after)+.05)
    return dict(fraction=float(np.mean(ratios>=4.5)),pixels=int(selected.sum()),minimum=float(np.min(ratios)),
                ratios=ratios)


def _safe_ink(background,alpha,seed,minimum,threshold=245,normal=False,light_text=False):
    selected=alpha>=threshold
    if not selected.any():return None,None
    def evaluate(color):
        colors=background[selected].astype(float);a=alpha[selected,None].astype(float)/255.
        pigment=np.broadcast_to(_rgb(color),colors.shape) if normal else colors*_rgb(color)/255.
        painted=np.rint(colors*(1-a)+pigment*a)
        before=e.light(colors);after=e.light(painted)
        ratios=(np.maximum(before,after)+.05)/(np.minimum(before,after)+.05)
        return dict(passed=bool(np.mean(ratios>=minimum)>=.99),fraction=float(np.mean(ratios>=minimum)),
            minimum_ratio=float(np.min(ratios)),sampled_pixels=int(selected.sum()),required_ratio=minimum,
            required_fraction=.99,alpha_threshold=threshold,blend='normal' if normal else 'multiply')
    initial=evaluate(seed)
    if initial['passed']:return seed,initial
    endpoint=np.full(3,255. if light_text else 0.)
    endpoint_check=evaluate(_hex(endpoint))
    if not endpoint_check['passed']:return None,endpoint_check
    # Move the observed pigment toward its mathematical contrast endpoint.
    low,high=0.,1.;original=_rgb(seed)
    for _ in range(16):
        middle=(low+high)/2;candidate=_hex(original*(1-middle)+endpoint*middle);check=evaluate(candidate)
        if check['passed']:high=middle
        else:low=middle
    color=_hex(original*(1-high)+endpoint*high);check=evaluate(color)
    check['seed_color']=seed;check['darkening_fraction']=high
    return color,check


def _source_font_sizes(source,layout):
    """Infer footer sizes only from the same outlined font as chart labels."""
    def signature(node):
        match=re.search(r'scale\(\s*([-+0-9.eE]+)(?:[ ,]+([-+0-9.eE]+))?\s*\)',node.get('transform',''))
        if not match:return None
        scale=abs(float(match[1]));references=[]
        for glyph in node.iter():
            if e.tag(glyph)!='use':continue
            href=glyph.get('href') or glyph.get('{http://www.w3.org/1999/xlink}href','')
            prefix=re.fullmatch(r'(.+?)[-_]\d+',href)
            if prefix is None:return None
            references.append(prefix[1])
        return (tuple(sorted(set(references))),scale) if references else None
    reference={}
    for component in source.components:
        if not component.chart or component.chart.get('native_reflow_kind')!='horizontal-bar' or not layout.get('chart_label_font_size'):continue
        categories={str(row[component.chart['encoding']['x']]) for row in component.chart['records']}
        for node in _original_group(component).iter():
            if node.get('data-text') not in categories:continue
            item=signature(node)
            if item:reference.setdefault(item[0],[]).append((item[1],float(layout['chart_label_font_size'])))
    if layout.get('body_font_size'):
        for component in source.components:
            if component.role!='body':continue
            lines=[n for n in _original_group(component).iter() if n.get('data-text') is not None]
            for node in lines[getattr(component,'body_heading_count',0):]:
                item=signature(node)
                if item:reference.setdefault(item[0],[]).append((item[1],float(layout['body_font_size'])))
    result={}
    for component in source.components:
        if component.role!='source':continue
        inferred=[]
        for node in _original_group(component).iter():
            if node.get('data-text') is None:continue
            item=signature(node)
            if not item or item[0] not in reference:continue
            inferred.append(item[1]*float(np.median([size/scale for scale,size in reference[item[0]]])))
        if inferred:result[component.id]=min(inferred)
    return result


def _font_floor(component,manifest,layout,relaxation=0.,source_font_sizes=None,policy=None):
    """Use input typography contracts; title/source/chart keep their native floor."""
    if component.role=='body':
        native_size=layout.get('body_font_size')
        minimum=manifest.get('typography',{}).get('minimum_body_font',policy['font_minimums']['body'])
        return min(1.,minimum/native_size)*(1-relaxation) if native_size else 1.-relaxation
    if component.role=='source' and source_font_sizes and component.id in source_font_sizes:
        return min(1.,policy['font_minimums']['source']/source_font_sizes[component.id])*(1-relaxation)
    return 1.-relaxation


def _collide(a,b):
    x,y,w,h=a;u,v,j,k=b
    return min(x+w,u+j)>max(x,u) and min(y+h,v+k)>max(y,v)


def _layout_relations(components,relationships):
    """Keep spatial topology without inventing vertical edges across columns."""
    by_id={c.id:c for c in components};relations=set()
    for a in components:
        for b in components:
            if a.id==b.id:continue
            ax,ay,aw,ah=a.box;bx,by,bw,bh=b.box
            if ay+ah<=by and min(ax+aw,bx+bw)>max(ax,bx):relations.add(('before',a.id,b.id))
            if ax+aw<=bx and min(ay+ah,by+bh)>max(ay,by):relations.add(('left',a.id,b.id))
    for pair in relationships.get('reading_order',[]):
        if not isinstance(pair,list) or len(pair)!=2 or any(identity not in by_id for identity in pair):
            raise InputContractError('Reading relationships must bind two existing component IDs.')
        a,b=(by_id[identity] for identity in pair)
        if a.box[1]+a.box[3]<=b.box[1]:axis='before'
        elif a.box[0]+a.box[2]<=b.box[0]:axis='left'
        else:raise InputContractError('A declared reading edge contradicts the source topology.')
        relations.add((axis,a.id,b.id))
    return sorted(relations)


def _global_fit(source,candidate_sets):
    """Choose all blocks together with explicit overlap and reading constraints."""
    options=[row for c in source.components for row in candidate_sets[c.id]]
    ids={c.id:[i for i,row in enumerate(options) if row['component_id']==c.id] for c in source.components}
    triples=[];lo=[];hi=[]
    def add(indices,upper,lower=-np.inf):
        number=len(lo)
        for index in indices:triples.append((number,index,1.))
        lo.append(lower);hi.append(upper)
    for indices in ids.values():add(indices,1.,1.)
    relations=getattr(source,'layout_relations',_layout_relations(source.components,{}))
    def violates(a,b):
        lookup={a['component_id']:a['box'],b['component_id']:b['box']}
        for mode,first,second in relations:
            if first not in lookup or second not in lookup:continue
            aa,bb=lookup[first],lookup[second]
            if (aa[1]+aa[3]>bb[1]) if mode=='before' else (aa[0]+aa[2]>bb[0]):return True
        return False
    conflicts=0
    for i,a in enumerate(options):
        for j in range(i+1,len(options)):
            b=options[j]
            if a['component_id']==b['component_id']:continue
            wrong=violates(a,b)
            if _collide(a['box'],b['box']) or wrong:add([i,j],1.);conflicts+=1
    matrix=coo_matrix(([v for _,_,v in triples],([r for r,_,_ in triples],[c for _,c,_ in triples])),shape=(len(lo),len(options))).tocsr()
    result=milp(np.array([row['score'] for row in options]),integrality=np.ones(len(options)),bounds=Bounds(0.,1.),
        constraints=LinearConstraint(matrix,lo,hi),options={'time_limit':45.})
    if result.x is None:return None,dict(status='infeasible',solver='SciPy/HiGHS',message=result.message)
    chosen=[row for row,value in zip(options,result.x) if value>.5]
    by_id={row['component_id']:row for row in chosen}
    overlap=[(a['component_id'],b['component_id']) for i,a in enumerate(chosen) for b in chosen[i+1:] if _collide(a['box'],b['box'])]
    order=[(mode,a,b) for mode,a,b in relations if
        ((by_id[a]['box'][1]+by_id[a]['box'][3]>by_id[b]['box'][1]) if mode=='before' else
         (by_id[a]['box'][0]+by_id[a]['box'][2]>by_id[b]['box'][0]))]
    if len(by_id)!=len(source.components) or overlap or order:raise ValueError('Selected CPU plan violates global geometry.')
    return [by_id[c.id] for c in source.components],dict(status='passed',solver='SciPy/HiGHS',
        candidates=len(options),binary_conflict_constraints=conflicts,source_topology_relations_checked=len(relations),
        overlap_pairs=overlap,reading_order_violations=order,all_components_selected_exactly_once=True)


def _expand_glyph_uses(page):
    """Expand validated local path-only glyphs into equivalent path instances."""
    definitions={n.get('id'):n for n in page.iter() if n.get('id')}
    parents={child:parent for parent in page.iter() for child in parent};count=0
    for node in list(page.iter()):
        if e.tag(node)!='use':continue
        href=node.get('href') or node.get('{http://www.w3.org/1999/xlink}href')
        target=definitions.get((href or '')[1:])
        if target is None or e.tag(target)!='path':raise ValueError('Only local path glyphs may be expanded.')
        attrs={k:v for k,v in node.attrib.items() if k.split('}')[-1] not in {'href','x','y','transform'}}
        attrs['data-original-glyph-ref']=href
        attrs['transform']=((node.get('transform','')+' ') if node.get('transform') else '')+f"translate({node.get('x','0')} {node.get('y','0')})"
        replacement=e.el('g',attrs);path=deepcopy(target);path.attrib.pop('id',None);replacement.append(path)
        parent=parents[node];index=list(parent).index(node);parent.remove(node);parent.insert(index,replacement);count+=1
    return count


def _translation(node):
    match=re.search(r'translate\(\s*([-+0-9.eE]+)(?:[ ,]+([-+0-9.eE]+))?\s*\)',node.get('transform',''))
    if not match:raise ValueError('Outlined text requires an explicit native translation.')
    return match,float(match[1]),float(match[2] or 0.)


def _native_line_height(source,component,original,line):
    """Measure a complete original line once without guessing font em units."""
    cache=getattr(component,'_line_height_cache',{})
    key=e.sha(e.raw(line))
    if key not in cache:
        canvas=e.canvas(source.width,source.height)
        for node in component.native:
            if e.tag(node)=='defs':canvas.append(deepcopy(node))
        parent=e.el('g',dict(original.attrib));parent.append(deepcopy(line));canvas.append(parent)
        bounds=e.raster(canvas,source.width,source.height).getchannel('A').getbbox()
        if bounds is None:raise ValueError('An original outlined label has no visible glyphs.')
        cache[key]=bounds[3]-bounds[1];component._line_height_cache=cache
    return cache[key]


def _wrap_heading_lines(source,component,group,lines,available_width):
    """Wrap native labels in order and move following labels by added height."""
    try:from .outline_wordwrap import wrap_outlined_group
    except ImportError:from outline_wordwrap import wrap_outlined_group
    shift=0.;audits=[]
    for before in lines:
        height=_native_line_height(source,component,group,before)
        adjusted=deepcopy(before)
        if shift:adjusted.set('transform',f'translate(0 {shift}) '+adjusted.get('transform',''))
        replacement,audit=wrap_outlined_group(adjusted,available_width,ink_height_px=height)
        index=list(group).index(before);group.remove(before);group.insert(index,replacement)
        extra=max(0,audit['line_count']-1)*audit['baseline_step_px'];shift+=extra
        audits.append(dict(audit,extra_height_px=extra))
    return shift,audits


def _native_variant(source,component,original,ink_box,available_width,body_ink_height=None):
    """Reflow chart plot width or a single outlined line at unchanged type scale."""
    group=deepcopy(original);changes=dict(chart_plot_compacted=False,outlined_wordwrap_applied=False,body_paragraph_reflow_applied=False)
    if component.chart and component.chart.get('native_reflow_kind')!='horizontal-bar':
        changes['frozen_native_chart']=True
        return group,list(ink_box),changes
    if not getattr(component,'native_flat',True) or component.role=='media':
        changes['frozen_native_component']=True
        return group,list(ink_box),changes
    text_groups=[n for n in group if n.get('data-text') is not None]
    if (component.role=='title' and len(text_groups)>1 and
        e.norm(' '.join(visible_lines(original)))==e.norm(getattr(component,'canonical_title_text','') or '')):
        # Source title lines are a wrapping decision, not a locked line count.
        # Reuse all exact glyphs and data-text groups as a single native
        # paragraph so a wider observed surface can consume spare width.
        from outline_wordwrap import wrap_outlined_lines
        try:
            replacements,title_audit=wrap_outlined_lines(text_groups,available_width)
        except ValueError:
            replacements=None
        if replacements is not None:
            for before,replacement in zip(text_groups,replacements):
                index=list(group).index(before);group.remove(before);group.insert(index,replacement)
            changes.update(outlined_wordwrap_applied=True,title_paragraph_reflow_applied=True,
                wordwrap=title_audit,type_scale_changed=False)
    if ink_box[2]<=available_width and not changes['outlined_wordwrap_applied']:return group,list(ink_box),changes
    if component.chart:
        bars=[n for n in group if e.tag(n)=='rect']
        if not bars or len(bars)!=len(component.chart['records']):
            changes['frozen_native_chart']=True
            return group,list(ink_box),changes
        widths=[float(n.get('width')) for n in bars];start=max(float(n.get('x','0')) for n in bars)
        old_plot=max(widths);old_right=max(float(n.get('x','0'))+float(n.get('width')) for n in bars)
        delta=ink_box[2]-available_width;factor=(old_plot-delta)/old_plot
        if factor<=0:return group,list(ink_box),changes
        labels=[]
        for node in group:
            if node.get('data-text') is None or not re.fullmatch(r'[-+0-9.,eE]+',node.get('data-text','')):continue
            match,x,y=_translation(node)
            if x>=old_right-1:labels.append((node,match,x,y))
        if len(labels)!=len(bars):
            changes['frozen_native_chart']=True
            return group,list(ink_box),changes
        for node,width in zip(bars,widths):node.set('width',str(width*factor))
        for node,match,x,y in labels:
            text=node.get('transform');node.set('transform',text[:match.start()]+f'translate({x-delta} {y})'+text[match.end():])
        values=[float(row[component.chart['encoding']['y']]) for row in component.chart['records']]
        original_scales=[width/value for width,value in zip(widths,values) if value]
        updated_scales=[float(node.get('width'))/value for node,value in zip(bars,values) if value]
        if not np.allclose(updated_scales,np.array(original_scales)*factor,rtol=1e-10,atol=1e-10):
            raise ValueError('Bar length ratios no longer preserve canonical values.')
        changes.update(chart_plot_compacted=True,plot_width_factor=factor,value_label_column_shift=-delta,
            canonical_bar_ratio_check_passed=True,bar_count=len(bars),type_scale_changed=False)
    elif not changes.get('title_paragraph_reflow_applied'):
        text_groups=[n for n in group if n.get('data-text') is not None]
        heading_count=getattr(component,'body_heading_count',1)
        if component.role=='body' and len(text_groups)>heading_count:
            try:from .outline_wordwrap import wrap_outlined_lines
            except ImportError:from outline_wordwrap import wrap_outlined_lines
            heading_shift,heading_audits=_wrap_heading_lines(source,component,group,text_groups[:heading_count],available_width)
            body_groups=text_groups[heading_count:]
            if heading_shift:
                shifted=[]
                for before in body_groups:
                    after=deepcopy(before);after.set('transform',f'translate(0 {heading_shift}) '+after.get('transform',''))
                    index=list(group).index(before);group.remove(before);group.insert(index,after);shifted.append(after)
                body_groups=shifted
            replacements,wrap_audit=wrap_outlined_lines(body_groups,available_width,ink_height_px=body_ink_height)
            wrap_audit['baseline_height_source']='Declared input body font size used as a conservative ink-height budget; complete resulting alpha bounds measured.'
            for before,replacement in zip(body_groups,replacements):
                index=list(group).index(before);group.remove(before);group.insert(index,replacement)
            changes.update(outlined_wordwrap_applied=True,body_paragraph_reflow_applied=True,wordwrap=wrap_audit,
                heading_wordwrap=heading_audits,extra_heading_height_px=heading_shift,type_scale_changed=False)
        elif text_groups:
            shift,audits=_wrap_heading_lines(source,component,group,text_groups,available_width)
            changes.update(outlined_wordwrap_applied=any(row['line_count']>1 for row in audits),
                wordwrap=dict(line_count=sum(row['line_count'] for row in audits),
                    baseline_step_px=max(row['baseline_step_px'] for row in audits)),
                label_wordwrap=audits,extra_heading_height_px=shift,type_scale_changed=False)
        else:return group,list(ink_box),changes
    # New line positions can initially extend past the original bottom edge;
    # measure them before translating the whole block into its final surface.
    estimated_bottom=source.height
    if changes['outlined_wordwrap_applied']:
        wrap=changes['wordwrap']
        line_count=wrap.get('line_count',1)
        line_step=wrap.get('line_height_px',wrap.get('baseline_step_px',body_ink_height or ink_box[3]))
        estimated_bottom=max(source.height,math.ceil(ink_box[1]+ink_box[3]+line_count*line_step+changes.get('extra_heading_height_px',0.)+16))
    if source.width*estimated_bottom>64_000_000:
        raise ValueError('Complete native wrapping exceeds the bounded offscreen measurement capacity.')
    canvas=e.canvas(source.width,estimated_bottom)
    for node in component.native:
        if e.tag(node)=='defs':canvas.append(deepcopy(node))
    canvas.append(deepcopy(group));bounds=e.raster(canvas,int(canvas.get('width')),int(canvas.get('height'))).getchannel('A').getbbox()
    if bounds is None:raise ValueError('Native reflow produced an empty group.')
    x,y,right,bottom=bounds
    if right>=source.width or bottom>=estimated_bottom:
        raise ValueError('Complete native wrapping touches the measurement edge; no clipped measurement is accepted.')
    return group,[x,y,right-x,bottom-y],changes


def fit_artwork(artwork,output_dir,fit_dir,relaxation=0.,policy=None,*,allow_relaxation=False):
    from adaptive_surface_detection import detect_surfaces,serializable_detection
    from native_browser import render_and_validate
    output=Path(output_dir).resolve();fit=Path(fit_dir).resolve();minimum_floor_relaxation=relaxation
    if fit.exists() and any(fit.iterdir()):raise ValueError('Fit output exists; preserve it and select a fresh fit folder.')
    fit.mkdir(parents=True,exist_ok=True)
    source,plan,packet,audit=_source(output/'inputs/infographic.svg',output/'inputs/layout.json')
    if minimum_floor_relaxation not in (0.,.1,.15):raise ValueError('Font floor relaxation must be zero, ten or fifteen percent.')
    if minimum_floor_relaxation and not allow_relaxation:
        raise ValueError('The orchestration controller must authorize its single bounded font-floor relaxation.')
    manifest,layout=packet['manifest'],packet['layout']
    original_art=Image.open(artwork)
    if 'A' in original_art.getbands() and original_art.getchannel('A').getextrema()!=(255,255):
        raise ValueError('The whole-page artwork must be opaque; no local alpha repair is permitted.')
    art=original_art.convert('RGB')
    if art.size!=(source.width,source.height):raise ValueError('Artwork must retain the original canvas.')
    policy=_policy(policy)
    source_font_sizes=_source_font_sizes(source,layout)
    save(fit/'source_font_contract.json',dict(inferred_native_source_sizes=source_font_sizes,
        inference='Shared outlined glyph-font collection calibrated against declared chart-label or body sizes; no inferred em units. Uncalibrated sources retain their native floor.',
        source_minimum_from_existing_policy=policy['font_minimums']['source'],
        source_preferred_from_existing_policy=policy['font_preferred']['source'],glyph_em_units_assumed=False))
    # The blueprint remains immutable. The fitter uses the approach's shared
    # proportional adaptation envelope around each original structural anchor.
    fraction=policy['envelope_fraction'];detection_plan=deepcopy(plan)
    for row in detection_plan:
        x,y,w,h=row['box'];left=max(0.,x-fraction*source.width);top=max(0.,y-fraction*source.height)
        right=min(source.width,x+w+fraction*source.width);bottom=min(source.height,y+h+fraction*source.height)
        # Reuse real unused pockets between structural neighbors. This is
        # derived from source geometry, not an image-specific coordinate fix.
        neighbors=[other for other in plan if other['component_id']!=row['component_id'] and
            min(x+w,other['box'][0]+other['box'][2])>max(x,other['box'][0])]
        preceding=[other['box'][1]+other['box'][3] for other in neighbors if other['box'][1]+other['box'][3]<=y]
        following=[other['box'][1] for other in neighbors if other['box'][1]>=y+h]
        gap=policy['component_gap']
        free_top=max(preceding)+gap if preceding else 0.
        free_bottom=min(following)-gap if following else float(source.height)
        top=min(top,max(0.,free_top));bottom=max(bottom,min(float(source.height),free_bottom))
        row['allowed_envelope']=[left,top,right-left,bottom-top]
        row['unused_vertical_pocket_bounds']=[free_top,free_bottom]
    save(fit/'fitting_detection_plan.json',detection_plan)
    detection=detect_surfaces(source,art,detection_plan,policy)
    from adaptive_surface_pockets import supplement_pocket_candidates
    detection=supplement_pocket_candidates(detection,policy)
    # Stage 2 supplies proposed cores after deterministic paper pre-seeding.
    # A proposed box grants no permission: every pixel must be observed quiet,
    # and actual native glyph/mark contrast and geometry remain mandatory.
    for identity,override in policy.get('stage2_surface_overrides',{}).items():
        if identity not in detection['components']:raise ValueError('Unknown seeded surface component: '+identity)
        box=[int(value) for value in override]
        if len(box)!=4 or min(box[2:])<=0:raise ValueError('Invalid seeded core box.')
        x,y,w,h=box;mask=detection['light_mask']
        if x<0 or y<0 or x+w>source.width or y+h>source.height:raise ValueError('Seeded surface is outside the canvas.')
        verified=bool(mask[y:y+h,x:x+w].all())
        record=detection['components'][identity]
        record['seeded_core_observed_quiet']=verified
        if verified:
            record['candidates'].append(dict(box=box,polarity='light',score=-.2,
                ink_hex=detection['palette']['ink_hex'],inscribed_in_usable_mask=True,
                native_glyph_fit_verified=False,seeded_core_observed_not_assumed=True))
        detection['audit']['components'][identity]=deepcopy(record)
    save(fit/'surface_detection.json',serializable_detection(detection))
    background=np.array(art);candidate_sets={};failures=[];native_variants={};variant_rejections=[]
    audit_by_id={row['component_id']:row for row in audit}
    for component in source.components:
        box=component.box;original=_original_group(component)
        ink_box=audit_by_id[component.id]['actual_ink_bbox'];ix,iy,iw,ih=ink_box
        choices=[]
        for surface in detection['components'][component.id]['candidates']:
            if surface['polarity']!='light' and component.role!='kpi':continue
            normal=surface['polarity']=='dark' or component.role=='media'
            sx,sy,sw,sh=surface['box']
            if component.role=='body':
                minimum=_font_floor(component,manifest,layout,minimum_floor_relaxation,source_font_sizes,policy)
                native_size=layout.get('body_font_size')
                sizes=manifest.get('typography',{}).get('body_font_sizes',[native_size] if native_size else [])
                scales={min(1.,float(size)/native_size) for size in sizes if native_size and isinstance(size,(int,float)) and size>0} or {1.}
                if minimum_floor_relaxation:scales.add(minimum)
                trials=sorted((value for value in scales if value>=minimum-1e-8),reverse=True)
            elif component.role=='title':
                minimum=_font_floor(component,manifest,layout,minimum_floor_relaxation,source_font_sizes,policy)
                trials=[None]+([minimum] if minimum<1. else [])
            else:trials=[None]
            for requested_scale in trials:
                wrap_width=(sw-4)/(requested_scale or 1.)
                variant_key=(component.id,round(wrap_width,8))
                if variant_key not in native_variants:
                    try:
                        native_variants[variant_key]=_native_variant(source,component,original,ink_box,wrap_width,layout.get('body_font_size'))
                    except ValueError as error:
                        # A narrow detected rectangle can fail a complete-word
                        # or plot-layout bound while other surfaces are usable.
                        native_variants[variant_key]=None
                        variant_rejections.append(dict(component_id=component.id,surface_box=surface['box'],
                            requested_font_scale=requested_scale,source_wrap_width=wrap_width,reason=str(error)))
                if native_variants[variant_key] is None:continue
                variant,variant_box,reflow_audit=native_variants[variant_key]
                vx,vy,vw,vh=variant_box
                scale=requested_scale if requested_scale is not None else min(1.,(sw-4)/vw,(sh-4)/vh)
                if scale+1e-8<_font_floor(component,manifest,layout,minimum_floor_relaxation,source_font_sizes,policy):continue
                native,cw,ch=_local_svg(source,component,variant,variant_box,scale)
                if cw>sw or ch>sh:continue
                x=round(min(max(ix-2,sx),sx+sw-cw));y=round(min(max(iy-2,sy),sy+sh-ch))
                crop=background[y:y+ch,x:x+cw]
                text,_,_=_local_svg(source,component,_text_only(variant),variant_box,scale)
                alpha=np.array(e.raster(text,cw,ch).getchannel('A'))
                if component.role=='media' and not np.any(alpha):
                    ink=surface.get('ink_hex') or detection['palette']['ink_hex']
                    check=dict(passed=True,applicable=False,reason='Informative media has no native caption ink; original media bytes and paint are preserved.')
                else:
                    ink,check=_safe_ink(crop,alpha,surface.get('ink_hex') or detection['palette']['ink_hex'],4.5,normal=normal,light_text=surface['polarity']=='dark')
                    if ink is None:continue
                styled=deepcopy(variant)
                for node in styled.iter():
                    if node.get('data-text') is not None:node.set('fill',ink)
                    if component.chart and component.chart.get('native_reflow_kind')=='horizontal-bar' and e.tag(node)=='line' and node.get('stroke'):node.set('stroke',ink)
                marks=[]
                if component.chart and component.chart.get('native_reflow_kind')=='horizontal-bar' and not reflow_audit.get('frozen_native_chart'):
                    bars=[node for node in styled if e.tag(node)=='rect']
                    if len(bars)!=len(component.chart['records']):raise ValueError('Native bar count differs from canonical records.')
                    for index,node in enumerate(bars):
                        only=e.el('g',dict(styled.attrib));only.append(deepcopy(node))
                        bar_svg,_,_=_local_svg(source,component,only,variant_box,scale)
                        bar_alpha=np.array(e.raster(bar_svg,cw,ch).getchannel('A'))
                        pigment,mark_check=_safe_ink(crop,bar_alpha,node.get('fill'),3.3,230)
                        if pigment is None:break
                        node.set('fill',pigment);node.set('data-record-index',str(index))
                        marks.append(dict(record_index=index,ink=pigment,contrast=mark_check))
                    if len(marks)!=len(bars):continue
                local,_,_=_local_svg(source,component,styled,variant_box,scale)
                rgba=e.raster(local,cw,ch);bounds=rgba.getchannel('A').getbbox()
                if not bounds or bounds[0]<1 or bounds[1]<1 or bounds[2]>cw-1 or bounds[3]>ch-1:continue
                displacement=((x-(ix-2))/source.width)**2+((y-(iy-2))/source.height)**2
                font_cost=(1-scale)*10
                if component.role=='source' and component.id in source_font_sizes:
                    actual_font=source_font_sizes[component.id]*scale
                    font_cost=max(0.,1-actual_font/policy['font_preferred']['source'])*10
                choices.append(dict(component_id=component.id,box=[x,y,cw,ch],surface_box=surface['box'],
                    scale=scale,ink=ink,ink_box=variant_box,text_contrast=check,mark_contrast=marks,native_reflow=reflow_audit,
                    selected_body_font_size=layout.get('body_font_size',0)*scale if component.role=='body' else None,
                    selected_chart_label_font_size=layout.get('chart_label_font_size',0)*scale if component.chart else None,
                    selected_source_font_size=source_font_sizes.get(component.id,0.)*scale if component.role=='source' else None,
                    score=font_cost+displacement+.2*(1-reflow_audit.get('plot_width_factor',1.)),
                    svg=e.raw(local).decode(),original_group=styled,ink_blend_mode='normal' if normal else 'multiply',
                    original_display_strings=visible_lines(original)))
        if not choices:failures.append(dict(component_id=component.id,reason='No observed quiet surface fits complete native outline group at input font floor.',
            native_ink_box=ink_box,minimum_uniform_scale=_font_floor(component,manifest,layout,minimum_floor_relaxation,source_font_sizes,policy),
            detected_candidates=len(detection['components'][component.id]['candidates']),
            minimum_unwrapped_native_ink_dimensions=[math.ceil(iw*_font_floor(component,manifest,layout,minimum_floor_relaxation,source_font_sizes,policy))+4,
                math.ceil(ih*_font_floor(component,manifest,layout,minimum_floor_relaxation,source_font_sizes,policy))+4],
            original_anchor_box=box))
        else:candidate_sets[component.id]=choices
    save(fit/'variant_rejections.json',variant_rejections)
    save(fit/'candidate_geometry.json',{identity:[{k:v for k,v in row.items() if k not in {'original_group','svg'}}
        for row in rows] for identity,rows in candidate_sets.items()})
    if failures:
        result=dict(status='failed',reason='observed_surfaces_do_not_fit_locked_native_groups',failures=failures,
            artwork_modified=False,content_dropped=False,partial_composite_published=False,
            unresolved_components=[row['component_id'] for row in failures],
            candidate_geometry_path=str(fit/'candidate_geometry.json'),
            minimum_font_floor_reduction_fraction=minimum_floor_relaxation,
            next_step='Use the cached alternate painting, then the authorized CPU font-floor pass, before surgical seam rescue.')
        save(fit/'validation_report.json',result);return result
    selected,packing=_global_fit(source,candidate_sets)
    save(fit/'global_packing.json',packing)
    if selected is None:
        result=dict(status='failed',reason='global_reading_order_or_noncollision_infeasible',packing=packing,
            artwork_modified=False,content_dropped=False,partial_composite_published=False)
        save(fit/'validation_report.json',result);return result
    page=e.canvas(source.width,source.height)
    page.append(e.el('title',text=manifest['title']))
    page.append(e.el('metadata',{'id':'riskscribe-manifest'},json.dumps(packet,ensure_ascii=False,sort_keys=True)))
    original_root=e.SafeET.fromstring(source.path.read_bytes())
    for node in original_root:
        if e.tag(node)=='defs':page.append(deepcopy(node))
    page.append(e.el('image',dict(x=0,y=0,width=source.width,height=source.height,
        href='data:image/png;base64,'+base64.b64encode(Path(artwork).read_bytes()).decode())))
    owner=e.el('g',{'id':'native-verified-content'});page.append(owner)
    fit_rows=[]
    for row in selected:
        x,y,cw,ch=row['box'];ix,iy,iw,ih=row['ink_box'];scale=row['scale']
        group=e.el('g',{'data-component':row['component_id'],'data-binding-id':row['component_id'],
            'style':'mix-blend-mode:'+row['ink_blend_mode'],'transform':f'translate({x+2-ix*scale} {y+2-iy*scale}) scale({scale})'})
        group.append(row['original_group']);owner.append(group)
        fit_rows.append({k:v for k,v in row.items() if k not in {'original_group','svg'}})
    expected=Counter(line for c in source.components for line in visible_lines(_original_group(c)))
    actual=Counter(n.get('data-text') for n in owner.iter() if n.get('data-text') is not None)
    if expected!=actual:raise ValueError('Composition changed original display strings.')
    definitions_before=[e.raw(n) for n in original_root if e.tag(n)=='defs']
    definitions_after=[e.raw(n) for n in page if e.tag(n)=='defs']
    if definitions_before!=definitions_after:raise ValueError('Glyph path definitions changed.')
    for component,row in zip(source.components,selected):
        before,after=_original_group(component),row['original_group']
        uses_before=[dict(n.attrib) for n in before.iter() if e.tag(n)=='use']
        uses_after=[dict(n.attrib) for n in after.iter() if e.tag(n)=='use']
        scales_before=[re.findall(r'scale\([^)]*\)',n.get('transform','')) for n in before.iter() if n.get('data-text') is not None]
        scales_after=[re.findall(r'scale\([^)]*\)',n.get('transform','')) for n in after.iter() if n.get('data-text') is not None]
        if uses_before!=uses_after or scales_before!=scales_after:
            raise ValueError('Original glyph attributes or native font scales changed.')
        if component.chart and component.chart.get('native_reflow_kind')=='horizontal-bar' and not row['native_reflow'].get('frozen_native_chart'):
            geometry=lambda group:[{k:n.get(k) for k in ('x','y','height','rx','ry','transform')}
                for n in group if e.tag(n)=='rect']
            if geometry(before)!=geometry(after):raise ValueError('Native row positions, zero baselines or bar heights changed.')
            factor=row['native_reflow'].get('plot_width_factor',1.)
            widths_before=[float(n.get('width')) for n in before if e.tag(n)=='rect']
            widths_after=[float(n.get('width')) for n in after if e.tag(n)=='rect']
            if not np.allclose(widths_after,np.array(widths_before)*factor,rtol=1e-10,atol=1e-10):
                raise ValueError('Native bar widths fail the common canonical scaling factor.')
        if component.chart and (component.chart.get('native_reflow_kind')!='horizontal-bar' or row['native_reflow'].get('frozen_native_chart')):
            def nontext(group):
                frozen=deepcopy(group)
                for parent in list(frozen.iter()):
                    for node in list(parent):
                        if node.get('data-text') is not None:parent.remove(node)
                return e.raw(frozen)
            if nontext(before)!=nontext(after):raise ValueError('Frozen native chart geometry or paint changed.')
    # Verify exact foreground RGBA identity before using path instances for
    # Chromium's safe-SVG exporter, which rejects even local <use> elements.
    proof_before=e.canvas(source.width,source.height)
    for node in page:
        if e.tag(node)=='defs':proof_before.append(deepcopy(node))
    proof_before.append(deepcopy(owner))
    proof_after=deepcopy(proof_before);expanded=_expand_glyph_uses(proof_after)
    first=e.raster(proof_before,source.width,source.height);second=e.raster(proof_after,source.width,source.height)
    if not np.array_equal(np.asarray(first),np.asarray(second)):raise ValueError('Glyph expansion changed native RGBA pixels.')
    _expand_glyph_uses(page)
    svg=fit/'final_infographic.svg';svg.write_bytes(e.raw(page))
    browser=render_and_validate(svg,fit/'final_infographic.png',source,fit_rows)
    save(fit/'browser_validation.json',browser);save(fit/'fit_plan.json',fit_rows)
    passed=browser['passed'] and all(row['text_contrast']['passed'] and all(mark['contrast']['passed'] for mark in row['mark_contrast']) for row in fit_rows)
    result=dict(status='passed' if passed else 'failed',passed=passed,
        source_svg_sha256=source.digest,artwork_sha256=e.sha(Path(artwork).read_bytes()),
        canonical_content_hash=packet['content_hash'],canonical_records=sum(len(c.chart['records']) for c in source.components if c.chart),
        original_wording_display_strings_and_glyph_paths_preserved=expected==actual,
        glyph_definition_bytes_unchanged=definitions_before==definitions_after,
        glyph_use_attributes_and_internal_font_scales_unchanged=True,
        safe_local_glyph_uses_expanded_to_paths_for_browser=expanded,
        glyph_expansion_rgba_pixel_identity_passed=True,
        chart_encoding_zero_baselines_and_value_proportions_preserved=True,chart_type_order_and_fullprecision_values_preserved=True,
        chart_plot_width_reflow_used=any(row['native_reflow']['chart_plot_compacted'] for row in fit_rows),
        outlined_wordwrapping_used=any(row['native_reflow']['outlined_wordwrap_applied'] for row in fit_rows),
        source_bytes_unchanged=e.sha(source.path.read_bytes())==source.digest,artwork_modified=False,
        opaque_coverup_rectangles_added=False,all_components_inside_shared_proportional_envelopes=True,
        fitting_envelope_fraction_of_canvas=fraction,blueprint_and_art_direction_anchors_unchanged=True,
        adjacent_unused_source_pockets_available_to_cpu_fitter=True,
        zero_boundary_overflows=True,zero_block_collisions=True,
        outlined_glyph_contrast_measurement='Actual rendered native outline alpha >=245; multiply; 4.5:1 at99% samples.',
        quantitative_mark_contrast_measurement='Every original bar alpha >=230; multiply; 3:1 at99% samples.',
        typography='Immutable glyph shapes and source strings; native font scales retained during wrapping/plot reflow; explicit component font-floor limits.',
        minimum_font_floor_reduction_fraction=minimum_floor_relaxation,
        global_packing=packing,
        png_from_exact_exported_svg=browser['published_png_from_exact_exported_svg'],
        human_editorial_approval_claimed=False,
        approach='Measured native-outline reflow, observed spatial surface capacity and global topology-constrained fitting.')
    save(fit/'validation_report.json',result)
    return result


def compose(artwork,output,fit_output,minimum_floor_relaxation=0.,**kwargs):
    """Compatibility name; the controller owns retries and their authorization."""
    return fit_artwork(artwork,output,fit_output,minimum_floor_relaxation,**kwargs)
