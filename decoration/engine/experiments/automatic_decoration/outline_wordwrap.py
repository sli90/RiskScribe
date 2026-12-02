"""Wrap validated native outline words without rebuilding glyphs or fonts.

The caller must render the result with the original definitions and verify its
actual ink bounds.  This module keeps every original ``use`` attribute intact;
only parent word translations introduce line breaks.
"""
from __future__ import annotations

from copy import deepcopy
import math
import re
import statistics
import xml.etree.ElementTree as ET


def _tag(node):
    return node.tag.rsplit('}',1)[-1]


def _scale(transform):
    """Extract axis-aligned scale without assuming font units per em."""
    sx=sy=1.
    pattern=re.compile(r'([A-Za-z]+)\s*\(([^)]*)\)')
    rest=pattern.sub('',transform or '').strip(' ,\t\r\n')
    if rest:
        raise ValueError('Unsupported outline text transform syntax.')
    for name,body in pattern.findall(transform or ''):
        values=[float(v) for v in re.split(r'[\s,]+',body.strip()) if v]
        if not all(math.isfinite(v) for v in values):
            raise ValueError('Non-finite outline text transform.')
        if name=='translate' and len(values) in (1,2):
            continue
        if name=='scale' and len(values) in (1,2):
            sx*=values[0];sy*=values[-1]
        elif name=='matrix' and len(values)==6 and values[1]==values[2]==0:
            sx*=values[0];sy*=values[3]
        else:
            raise ValueError('Outline wrapping requires axis-aligned translate/scale transforms.')
    if sx<=0 or sy==0:
        raise ValueError('Outline wrapping requires positive horizontal and nonzero vertical scale.')
    return sx,sy


def wrap_outlined_group(group,max_width_px,line_height_factor=1.25,*,ink_height_px=None):
    """Return ``(copy, audit)`` with whole words reflowed at the same font scale.

    ``group`` is a single ``g[data-text]`` with flat local glyph ``use`` children,
    or a component wrapper containing exactly one such line.  Both exports that
    include whitespace glyphs and exports that omit them are accepted when the
    character-to-glyph count is unambiguous. ``ink_height_px`` should be the
    caller's measured one-line ink height. Without it baseline spacing is only
    estimated from native advances and the audit says so.
    """
    if not math.isfinite(float(max_width_px)) or float(max_width_px)<=0:
        raise ValueError('A positive finite outline wrapping width is required.')
    if not math.isfinite(float(line_height_factor)) or float(line_height_factor)<1.:
        raise ValueError('Line-height factor must be finite and at least one.')
    result=deepcopy(group)
    lines=[n for n in result.iter() if n.get('data-text') is not None]
    if len(lines)!=1:
        raise ValueError('Wrap one original data-text line at a time.')
    line=lines[0];text=line.get('data-text','')
    if not text or '\n' in text or '\r' in text:
        raise ValueError('Outline wrapping requires one nonempty original line.')
    children=list(line)
    if not children or any(_tag(n)!='use' for n in children):
        raise ValueError('Outlined text must have flat use-only children.')
    before=[dict(n.attrib) for n in children]
    sx,sy=_scale(line.get('transform',''))
    if len(children)==len(text):
        mapping={i:i for i in range(len(text))};mode='all_characters'
    elif len(children)==sum(not char.isspace() for char in text):
        mapping={i:j for j,i in enumerate(i for i,char in enumerate(text) if not char.isspace())}
        mode='non_whitespace_characters'
    else:
        raise ValueError('Original character/glyph mapping is not one-to-one; no retyping is allowed.')
    xs=[float(n.get('x','0')) for n in children]
    ys=[float(n.get('y','0')) for n in children]
    if not all(math.isfinite(v) for v in [*xs,*ys]):
        raise ValueError('Non-finite native glyph positions.')
    if any(b<a for a,b in zip(xs,xs[1:])) or len(set(ys))!=1:
        raise ValueError('Native glyphs must form a single left-to-right baseline.')
    if any(n.get('transform') for n in children):
        raise ValueError('Per-glyph transforms need an explicit advance contract.')
    advances=[b-a for a,b in zip(xs,xs[1:]) if b>a]
    if not advances:
        raise ValueError('At least two positioned glyphs are needed to measure native advances.')
    # A last-glyph advance is not serialized by this export. Using the largest
    # observed native gap is deliberately conservative; the actual raster
    # bounds remain a required independent check by the caller.
    terminal_advance=max(advances)
    word_matches=list(re.finditer(r'\S+',text))
    if not word_matches:
        raise ValueError('A whitespace-only outline line cannot be wrapped.')
    words=[]
    for number,match in enumerate(word_matches):
        start=0 if number==0 else match.start()
        stop=word_matches[number+1].start() if number+1<len(word_matches) else len(text)
        indices=[mapping[i] for i in range(start,stop) if i in mapping]
        visible=[mapping[i] for i in range(match.start(),match.end()) if i in mapping]
        if not indices or not visible:
            raise ValueError('An original word has no native glyphs.')
        first=xs[visible[0]]
        last=xs[visible[-1]]
        next_start=(xs[mapping[word_matches[number+1].start()]]
                    if number+1<len(word_matches) else last+terminal_advance)
        word_width=(next_start-first if number+1<len(word_matches) else last-first+terminal_advance)
        words.append(dict(indices=indices,first=first,advance=next_start-first,width=word_width,
                          text=match.group(0)))
    base_x=words[0]['first'];width_units=float(max_width_px)/sx
    baseline_height_source='caller_measured_native_ink_height'
    if ink_height_px is None:
        # The estimate is for convenience only. Supplying a measured ink height
        # is required for a trustworthy baseline-spacing claim.
        ink_height_px=terminal_advance*abs(sx)
        baseline_height_source='native_advance_estimate_requires_raster_validation'
    if not math.isfinite(float(ink_height_px)) or float(ink_height_px)<=0:
        raise ValueError('Measured ink height must be positive and finite.')
    baseline_step_px=float(ink_height_px)*float(line_height_factor)
    placements=[];cursor=0.;line_index=0;estimated_widths=[]
    for word in words:
        if word['width']>width_units+1e-8:
            raise ValueError('A complete original word exceeds the available width.')
        if cursor and cursor+word['width']>width_units+1e-8:
            estimated_widths.append(cursor*sx);line_index+=1;cursor=0.
        placements.append((word,base_x+cursor-word['first'],line_index*baseline_step_px/sy))
        cursor+=word['advance']
    estimated_widths.append(cursor*sx)
    if line_index:
        for node in children:line.remove(node)
        namespace=line.tag.rsplit('}',1)[0]+'}' if '}' in line.tag else ''
        for word,dx,dy in placements:
            wrapper=ET.Element(namespace+'g',{'transform':f'translate({dx:.12g} {dy:.12g})',
                'data-native-outline-word':word['text']})
            for index in word['indices']:wrapper.append(children[index])
            line.append(wrapper)
    after=[dict(n.attrib) for n in line.iter() if _tag(n)=='use']
    if before!=after or line.get('data-text')!=text:
        raise ValueError('Outline wrapping changed original glyph attributes or source wording.')
    return result,dict(status='wrapped' if line_index else 'unchanged',
        line_count=line_index+1,original_text=text,glyph_count=len(children),
        character_glyph_mapping=mode,original_glyph_attributes_and_order_preserved=True,
        original_outer_transform_preserved=True,font_scale_preserved=True,
        requested_width_px=float(max_width_px),estimated_line_widths_px=estimated_widths,
        baseline_step_px=baseline_step_px,baseline_height_source=baseline_height_source,
        final_raster_bounds_validation_required=True)


def _affine(transform):
    """Return diagonal SVG transform (sx, sy, tx, ty) in parent coordinates."""
    sx=sy=1.;tx=ty=0.
    pattern=re.compile(r'([A-Za-z]+)\s*\(([^)]*)\)')
    if pattern.sub('',transform or '').strip(' ,\t\r\n'):
        raise ValueError('Unsupported native outline transform syntax.')
    for name,body in pattern.findall(transform or ''):
        values=[float(v) for v in re.split(r'[\s,]+',body.strip()) if v]
        if not all(math.isfinite(v) for v in values):
            raise ValueError('Non-finite native outline transform.')
        if name=='translate' and len(values) in (1,2):
            tx+=sx*values[0];ty+=sy*(values[1] if len(values)==2 else 0.)
        elif name=='scale' and len(values) in (1,2):
            sx*=values[0];sy*=values[-1]
        elif name=='matrix' and len(values)==6 and values[1]==values[2]==0:
            tx+=sx*values[4];ty+=sy*values[5];sx*=values[0];sy*=values[3]
        else:
            raise ValueError('Native paragraph wrapping requires diagonal transforms.')
    if sx<=0 or sy==0:
        raise ValueError('Native paragraph wrapping requires positive horizontal scale.')
    return sx,sy,tx,ty


def wrap_outlined_lines(groups,max_width_px,ink_height_px=None,line_height_factor=1.25):
    """Reflow original same-font line groups as one paragraph without retyping.

    Groups must share a parent coordinate system and serialized font scale.
    Each original outer group retains its exact attributes and ``data-text``;
    translations on inner word groups place their original glyphs on new rows.
    When measured ink height is omitted, the original baseline spacing is kept.
    The caller must still verify complete raster bounds and collisions.
    """
    groups=list(groups)
    if not groups:raise ValueError('A native paragraph needs original line groups.')
    if not math.isfinite(float(max_width_px)) or float(max_width_px)<=0:
        raise ValueError('A positive finite paragraph wrapping width is required.')
    if not math.isfinite(float(line_height_factor)) or float(line_height_factor)<1.:
        raise ValueError('Line-height factor must be finite and at least one.')
    if len(groups)==1:
        wrapped,audit=wrap_outlined_group(groups[0],max_width_px,line_height_factor,
            ink_height_px=ink_height_px)
        return [wrapped],dict(audit,original_line_count=1,paragraph_text=groups[0].get('data-text',''))
    result=[deepcopy(group) for group in groups]
    records=[];all_advances=[];font_styles=[];font_prefixes=[]
    for group in result:
        text=group.get('data-text')
        if not isinstance(text,str) or not text or '\n' in text or '\r' in text:
            raise ValueError('Each original paragraph line needs one nonempty data-text.')
        uses=list(group)
        if not uses or any(_tag(node)!='use' for node in uses):
            raise ValueError('Original paragraph lines must contain flat use glyphs.')
        if len(uses)==len(text):mapping={i:i for i in range(len(text))}
        elif len(uses)==sum(not char.isspace() for char in text):
            mapping={i:j for j,i in enumerate(i for i,char in enumerate(text) if not char.isspace())}
        else:raise ValueError('Original paragraph character/glyph mapping is ambiguous.')
        xs=[float(node.get('x','0')) for node in uses];ys=[float(node.get('y','0')) for node in uses]
        if (not all(math.isfinite(v) for v in [*xs,*ys]) or
            any(b<a for a,b in zip(xs,xs[1:])) or len(set(ys))!=1 or
            any(node.get('transform') for node in uses)):
            raise ValueError('Original paragraph glyph positions need one monotone baseline.')
        affine=_affine(group.get('transform',''))
        all_advances.extend((b-a)*affine[0] for a,b in zip(xs,xs[1:]) if b>a)
        font_styles.append(tuple(group.get(key) for key in ('font-family','font-weight','font-style')))
        prefixes=set()
        for node in uses:
            href=node.get('href') or node.get('{http://www.w3.org/1999/xlink}href')
            if not href or not href.startswith('#'):raise ValueError('Only local original glyph references are supported.')
            # This exporter identifies its outline font before a numeric glyph
            # suffix. Do not assume separate unknown glyph collections agree.
            match=re.fullmatch(r'(.+?)[-_](\d+)',href)
            if match is None:raise ValueError('A declared font/glyph identifier contract is required.')
            prefixes.add(match[1])
        font_prefixes.append(prefixes)
        records.append(dict(group=group,text=text,uses=uses,xs=xs,ys=ys,mapping=mapping,
            affine=affine,attrs=dict(group.attrib),glyph_attrs=[dict(node.attrib) for node in uses]))
    sx,sy=records[0]['affine'][:2]
    if (any(abs(row['affine'][0]-sx)>1e-12 or abs(row['affine'][1]-sy)>1e-12 for row in records) or
        any(style!=font_styles[0] for style in font_styles) or
        any(prefixes!=font_prefixes[0] for prefixes in font_prefixes)):
        raise ValueError('Paragraph lines must use the same serialized font and scale.')
    if not all_advances:raise ValueError('Native paragraph advances could not be measured.')
    terminal_advance_px=max(all_advances)
    baselines=[row['affine'][3]+row['affine'][1]*row['ys'][0] for row in records]
    if any(b<=a for a,b in zip(baselines,baselines[1:])):
        raise ValueError('Original paragraph line order must have increasing baselines.')
    if ink_height_px is None:
        baseline_step_px=min(b-a for a,b in zip(baselines,baselines[1:]))
        baseline_source='original_serialized_baseline_spacing'
    else:
        if not math.isfinite(float(ink_height_px)) or float(ink_height_px)<=0:
            raise ValueError('Measured paragraph ink height must be positive and finite.')
        baseline_step_px=float(ink_height_px)*float(line_height_factor)
        baseline_source='caller_measured_native_ink_height'
    origin_x=min(row['affine'][2] for row in records);origin_y=baselines[0]
    words=[]
    for record in records:
        matches=list(re.finditer(r'\S+',record['text']))
        if not matches:raise ValueError('Original paragraph line contains no words.')
        for number,match in enumerate(matches):
            start=0 if number==0 else match.start()
            stop=matches[number+1].start() if number+1<len(matches) else len(record['text'])
            indices=[record['mapping'][i] for i in range(start,stop) if i in record['mapping']]
            visible=[record['mapping'][i] for i in range(match.start(),match.end()) if i in record['mapping']]
            first=record['xs'][visible[0]];last=record['xs'][visible[-1]]
            advance=((record['xs'][record['mapping'][matches[number+1].start()]]-first)*sx
                if number+1<len(matches) else (last-first)*sx+terminal_advance_px)
            words.append(dict(record=record,indices=indices,first=first,advance=advance,text=match.group(0)))
    cursor=0.;row_index=0;line_widths=[];placements=[]
    for word in words:
        if word['advance']>float(max_width_px)+1e-8:
            raise ValueError('A complete original paragraph word exceeds available width.')
        if cursor and cursor+word['advance']>float(max_width_px)+1e-8:
            line_widths.append(cursor);cursor=0.;row_index+=1
        record=word['record'];ax,ay,tx,ty=record['affine']
        dx=(origin_x+cursor-tx)/ax-word['first']
        dy=(origin_y+row_index*baseline_step_px-ty)/ay-record['ys'][0]
        placements.append((word,dx,dy));cursor+=word['advance']
    line_widths.append(cursor)
    for record in records:
        for node in record['uses']:record['group'].remove(node)
    for word,dx,dy in placements:
        record=word['record'];group=record['group']
        namespace=group.tag.rsplit('}',1)[0]+'}' if '}' in group.tag else ''
        wrapper=ET.Element(namespace+'g',{'transform':f'translate({dx:.12g} {dy:.12g})',
            'data-native-outline-word':word['text']})
        for index in word['indices']:wrapper.append(record['uses'][index])
        group.append(wrapper)
    for record in records:
        if record['attrs']!=dict(record['group'].attrib):raise ValueError('Original outer line attributes changed.')
        actual=[dict(node.attrib) for node in record['group'].iter() if _tag(node)=='use']
        if actual!=record['glyph_attrs']:raise ValueError('Original paragraph glyph attributes or order changed.')
    paragraph=' '.join(record['text'] for record in records)
    if ' '.join(word['text'] for word in words)!=' '.join(paragraph.split()):
        raise ValueError('Original paragraph word sequence changed.')
    return result,dict(status='reflowed',original_line_count=len(records),line_count=row_index+1,
        paragraph_text=paragraph,word_count=len(words),glyph_count=sum(len(row['uses']) for row in records),
        original_outer_line_attributes_and_data_text_preserved=True,
        original_glyph_attributes_and_order_preserved=True,word_sequence_preserved=True,font_scale_preserved=True,
        requested_width_px=float(max_width_px),estimated_line_widths_px=line_widths,
        baseline_step_px=baseline_step_px,baseline_height_source=baseline_source,
        paragraph_origin_px=[origin_x,origin_y],final_raster_bounds_validation_required=True)
