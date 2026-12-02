"""Record-backed SVG chart reflow into a measured width and height.

These adapters regenerate native chart geometry, never scale a chart bitmap or
substitute its selected type. Display strings remain exactly the source strings.
"""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import json
import math
import re

import engine as e
import chart_reflow as r

SUPPORTED_KINDS = frozenset(('horizontal-bar', 'line', 'bubble', 'treemap'))


class ChartFitError(ValueError):
    """The requested surface cannot hold the complete selected native chart."""


def minimum_surface_dimensions(kind):
    """Renderer capacity floor; complete-label measurement remains authoritative."""
    if kind not in SUPPORTED_KINDS:
        raise ValueError('Unsupported selected chart type.')
    return (360,260) if kind in ('line','bubble') else (60,100)


def _palette(palette):
    if not isinstance(palette, dict) or not all(palette.get(key) for key in ('ink_hex', 'accent_hex', 'paper_hex')):
        raise ValueError('An explicit artwork-derived ink/accent/paper palette is required.')
    return palette


def _colors(keys, defaults, palette):
    keys = list(dict.fromkeys(keys))
    supplied = palette.get('category_colors')
    if isinstance(supplied, dict):
        if not all(key in supplied for key in keys):
            raise ValueError('Category palette does not cover every locked category.')
        colors = [supplied[key] for key in keys]
    elif supplied is not None:
        if len(supplied) < len(keys):
            raise ValueError('Category palette has fewer colors than locked categories.')
        colors = list(supplied[:len(keys)])
    else:
        colors = [defaults[index % len(defaults)] for index in range(len(keys))]
    if len(set(colors)) != len(keys):
        raise ValueError('Distinct source categories require distinct palette colors.')
    return dict(zip(keys, colors))


def _backed_label_colors(mapping,palette,policy):
    """Darken proposed pigments only as needed for light native knockout labels.

    A whole-chart multiply group prints its light labels as paper times label
    pigment. Contrast must therefore be against paper times the mark pigment,
    rather than against the paper alone. No artwork pixels or data change.
    """
    def rgb(value):return [int(value[i:i+2],16) for i in (1,3,5)]
    import numpy as np
    paper=np.array(rgb(palette['paper_hex']),dtype=float)
    label=palette.get('light_text_hex') or palette['paper_hex']
    label_print=paper*np.array(rgb(label))/255
    label_luma=float(e.light(label_print));result={};trace=[]
    # Small native value type can include colored LCD antialias pixels even
    # when alpha is fully opaque. Reserve pigment contrast for that fringe;
    # the actual rendered glyph probe remains the publication gate.
    target=policy.get('contrast_ratio',4.5)*1.25
    for key,value in mapping.items():
        seed=np.array(rgb(value),dtype=float)
        for step in range(101):
            amount=step/100
            pigment=np.rint(seed*(1-amount)).astype(int)
            printed=paper*pigment/255
            mark_luma=float(e.light(printed));ratio=(max(label_luma,mark_luma)+.05)/(min(label_luma,mark_luma)+.05)
            color='#%02X%02X%02X'%tuple(pigment)
            if label_luma>mark_luma and ratio>=target and color not in result.values():break
        else:raise ChartFitError('Observed pigments cannot support distinct marks with legible light value labels.')
        result[key]=color;trace.append(dict(category=key,proposed_pigment=value,printed_pigment=color,
            derived_darkening_fraction=amount,light_label_hex=label,sampled_paper_hex=palette['paper_hex'],
            intended_multiply_contrast=ratio,minimum_intended_contrast=target))
    return result,label,trace


def _text(group, text, x, y, size, font, ink, bold=False, anchor='start'):
    group.append(e.el('text', dict(x=x, y=y, **{'font-size': size, 'font-family': font,
        'font-weight': 700 if bold else 400, 'fill': ink, 'text-anchor': anchor}), text))


def _record(mark, index, row, category):
    mark.set('data-canonical-record-index', str(index))
    mark.set('data-canonical-record-sha256', e.sha(e.canonical(row)))
    mark.set('data-category-key', str(category))
    mark.append(e.el('metadata', text=json.dumps(row, sort_keys=True, ensure_ascii=False)))


def measure_labels(group, width, height):
    """Measure real font rectangles, including anchors, wraps and rotated axes."""
    boxes = []
    for node in group.iter():
        if e.tag(node) != 'text':
            continue
        family = node.get('font-family')
        size = float(node.get('font-size'))
        face = e.font(family, round(size), node.get('font-weight') in ('700', '800', 'bold'))
        runs = list(node) if len(node) else [node]
        for run in runs:
            text = ''.join(run.itertext())
            if not text:
                continue
            x = float(run.get('x', node.get('x', 0))); y = float(run.get('y', node.get('y', 0)))
            advance = face.getlength(text)
            anchor = node.get('text-anchor', 'start')
            if anchor == 'middle': x -= advance / 2
            elif anchor == 'end': x -= advance
            a, b, c, d = face.getbbox(text, anchor='ls')
            points = [(x+a, y+b), (x+c, y+b), (x+c, y+d), (x+a, y+d)]
            transform = node.get('transform', '')
            if transform:
                match = re.fullmatch(r'rotate\(\s*([-+.\d]+)[ ,]+([-+.\d]+)[ ,]+([-+.\d]+)\s*\)', transform)
                if not match:
                    raise ValueError('Unmeasured chart label transform.')
                angle, cx, cy = map(float, match.groups()); sine = math.sin(math.radians(angle)); cosine = math.cos(math.radians(angle))
                points = [(cx+(px-cx)*cosine-(py-cy)*sine, cy+(px-cx)*sine+(py-cy)*cosine) for px, py in points]
            left = min(p[0] for p in points); right = max(p[0] for p in points)
            top = min(p[1] for p in points); bottom = max(p[1] for p in points)
            boxes.append(dict(text=text, bounds=[left, top, right, bottom]))
    outside = [index for index, item in enumerate(boxes) if item['bounds'][0] < -.5 or item['bounds'][1] < -.5 or
               item['bounds'][2] > width+.5 or item['bounds'][3] > height+.5]
    overlap = []
    for index, item in enumerate(boxes):
        a, b, c, d = item['bounds']
        for other_index, other in enumerate(boxes[index+1:], index+1):
            x, y, r_, s = other['bounds']
            if max(0, min(c, r_)-max(a, x))*max(0, min(d, s)-max(b, y)) > .5:
                overlap.append([index, other_index])
    return dict(passed=not outside and not overlap, label_count=len(boxes),
                clipped_label_indices=outside, overlapping_label_pairs=overlap,
                method='installed font metrics, actual text anchors and explicit rotated-axis bounds')


def _bar(c, width, height, policy, palette):
    candidate = e.bar_block(c, width, policy)
    if candidate is None:
        raise ChartFitError('The complete bar labels and value labels exceed this surface width.')
    group, minimum_height, _ = candidate
    if height < minimum_height:
        raise ChartFitError('The surface height is below the complete measured bar-chart minimum.')
    q = c.chart
    mapping = _colors(q['colors'], list(dict.fromkeys(q['colors'])), palette)
    x, top, plot_width, old_height = [float(group.get('data-plot-' + key)) for key in ('x', 'y', 'width', 'height')]
    bottom = height - 20
    row_height = (bottom - top) / len(q['records'])
    group.set('data-plot-height', str(bottom - top))
    texts = [node for node in group if e.tag(node) == 'text']
    for node in group:
        if e.tag(node) == 'line':
            node.set('y1', str(top)); node.set('y2', str(bottom)); node.set('stroke', palette['ink_hex'])
    for node in texts[3:6]:
        node.set('y', str(bottom + 13))
    marks = [node for node in group if node.get('data-record-index') is not None]
    for index, (mark, row) in enumerate(zip(marks, q['records'])):
        center = top + (index + .5) * row_height
        mark.set('y', str(center - row_height * .31)); mark.set('height', str(row_height * .62))
        mark.set('fill', mapping[q['colors'][index]])
        _record(mark, index, row, q['colors'][index])
        label, value = texts[6 + index * 2:8 + index * 2]
        label.set('y', str(center + float(label.get('font-size')) * .32))
        value.set('y', str(center + 3.2))
    e.apply_ink(group, palette['ink_hex'])
    return group, mapping


def _line_or_bubble(c, width, height, policy, palette):
    q = c.chart
    context = q.get('reflow_context')
    if not context:
        raise ValueError('Canonical line/bubble rendering requires an archived field contract.')
    if width < 360 or height < 260:
        raise ChartFitError('The selected line/bubble renderer requires at least 360 by 260 pixels.')
    style = deepcopy(context['style'])
    style.update(_suppress_chart_container=True, ink=palette['ink_hex'], muted=palette['ink_hex'],
                 surface=palette.get('card_hex', palette['paper_hex']), paper=palette['paper_hex'],
                 font_family=policy['preferred_fonts']['body'],
                 headline_font_family=policy['preferred_fonts']['display'],
                 body_font_family=policy['preferred_fonts']['body'],
                 visual_language='structured', chart_treatment='open_plot')
    style['chart_style'].update(series_label_mode='legend', line_marker='circle', frame_accent='none', mark_opacity=1.)
    rows = r.ordered_records(c)
    fields = context['fields']
    categories = ([str(row.get(fields['group_field']) or 'Series') for row in rows]
                  if q['kind'] == 'line' and fields.get('group_field') else
                  [str(row[fields['x_field']]) for row in rows] if q['kind'] == 'bubble' else ['single'])
    mapping = _colors(categories, style['chart_colors'], palette)
    label_ink=None;label_color_trace=[]
    if q['kind']=='bubble':mapping,label_ink,label_color_trace=_backed_label_colors(mapping,palette,policy)
    style['chart_colors'] = list(mapping.values())
    binding = deepcopy(context['binding'])
    binding['content_payload']['chart_title'] = q['strings'][0]
    if q['kind'] == 'line':
        binding['content_payload']['chart_subtitle'] = q['strings'][2]
    reserve = 0.
    if q['kind'] == 'line':
        face = e.font(policy['preferred_fonts']['body'], max(11, policy['font_minimums']['chart']))
        end_width = max(face.getlength(str(row[fields['x_field']])) for row in rows)
        reserve = max(0., end_width / 2 + 6 - 22)
    renderer = r.charts.render_line if q['kind'] == 'line' else r.charts.render_bubble
    fragment, audit = renderer(binding, q['records'], q['target'], {},
                                dict(x=0, y=0, width=width-reserve, height=height), style)
    if any(audit.get(key) != value for key, value in fields.items()):
        raise ValueError('Renderer changed the locked chart field mapping.')
    native = e.SafeET.fromstring('<svg xmlns="' + e.NS + '">' + fragment + '</svg>')[0]
    group = e.el('g', {'data-component': c.id, 'data-chart': q['kind'], 'data-target': q['target'],
        'data-encoding-sha256': context['audit_sha256'], 'data-records-sha256': q['records_sha256'],
        'data-marker-scale': str(r.charts.marker_scale(style))})
    group.append(native)
    if label_color_trace:group.set('data-backed-label-palette-audit',json.dumps(label_color_trace,sort_keys=True))
    for node in native.iter():
        if node.get('data-chart-style', '').startswith('plot-') and e.tag(node) == 'rect':
            for key in ('x', 'y', 'width', 'height'):
                group.set('data-plot-' + key, node.get(key))
            node.set('fill', 'none'); node.set('stroke', 'none')
        if e.tag(node) == 'text':
            node.set('font-size', str(max(float(node.get('font-size', '10')), policy['font_minimums']['chart'])))
    marks = [node for node in native.iter() if e.tag(node) == 'circle']
    if len(marks) != len(rows):
        raise ValueError('The selected chart must retain one native mark for every canonical observation.')
    for index, (mark, row) in enumerate(zip(marks, rows)):
        category = categories[index] if len(categories) > 1 else categories[0]
        mark.set('fill', mapping[category])
        mark.set('data-observation-index', str(index))
        mark.set('data-observation-sha256', e.sha(e.canonical(row)))
        _record(mark, index, row, category)
        if q['kind'] == 'bubble':
            for node in native.iter():
                if e.tag(node) != 'text':
                    continue
                if (abs(float(node.get('x', 0)) - float(mark.get('cx'))) < .02 and
                        abs(float(node.get('y', 0)) - float(mark.get('cy'))) <= max(6., float(mark.get('r')) / 2)):
                    node.set('data-fixed-ink', 'true'); node.set('data-backed-label', 'true')
                    node.set('fill',label_ink)
                    node.set('data-canonical-value-label-index', str(index))
    return group, mapping


def _treemap(c, width, height, policy, palette):
    q = c.chart; rows = q['records']
    label_field = q.get('label_field') or r.charts.label_key(rows)
    value_field = q.get('value_field') or r.charts.value_key(rows, 'treemap')
    labels = [str(row[label_field]) for row in rows]
    numbers = [float(row[value_field]) for row in rows]
    if len(set(labels)) != len(labels) or any(not math.isfinite(value) or value <= 0 for value in numbers):
        raise ValueError('Treemap reflow requires uniquely labeled, finite positive canonical records.')
    old_tiles = [node for node in c.native.iter() if node.get('data-chart-style', '').startswith('treemap-') and e.tag(node) == 'rect']
    if len(old_tiles) != len(rows):
        raise ValueError('Native treemap tiles do not match the canonical record count.')
    ordered = sorted(range(len(rows)), key=lambda index: -numbers[index])
    defaults = {labels[index]: old_tiles[order].get('fill') for order, index in enumerate(ordered)}
    mapping = _colors(labels, [defaults[label] for label in labels], palette)
    strings = q['strings']
    if len(strings) < 3:
        raise ValueError('Treemap source headers are incomplete.')
    remaining = Counter(strings[3:]); entries = []
    unit = r.charts.unit_for_field(value_field)
    for label, row in zip(labels, rows):
        value = r.charts.format_number(row[value_field]) + unit
        pair = []
        for text in (label, value):
            if remaining[text]:
                pair.append(text); remaining[text] -= 1
        combined = label + ' ' + value
        legend = []
        if remaining[combined]:
            legend.append(combined); remaining[combined] -= 1
        entries.append((pair, legend))
    if +remaining:
        raise ValueError('Treemap source labels have no unambiguous canonical formatting association.')
    body = policy['preferred_fonts']['body']; display = policy['preferred_fonts']['display']
    size = max(policy['font_minimums']['chart'], policy.get('font_preferred', {}).get('chart', 11))
    face = e.font(body, round(size)); bold_face=e.font(body,round(size),True)
    line_step = max(size * 1.4, size + 3);padding=max(4.,size*.6)
    title_size=max(18.,policy['font_minimums']['chart']);title_face=e.font(display,round(title_size),True)
    title_lines=e.wrap(strings[0],title_face,width-16)
    scope_lines=e.wrap(strings[1],face,width-16);caption_lines=e.wrap(strings[2],face,width-16)
    if not title_lines or not scope_lines or not caption_lines:
        raise ChartFitError('The original treemap headers contain an unbreakable label wider than this surface.')
    header_nodes=[]
    def header(text,lines,font,font_size,bold,x,baseline,step,anchor='start'):
        node=e.el('text',{'font-family':font,'font-size':font_size,'font-weight':700 if bold else 400,
                         'fill':palette['ink_hex'],'text-anchor':anchor})
        if len(lines)==1:node.set('x',str(x));node.set('y',str(baseline));node.text=text
        else:
            for index,line in enumerate(lines):
                node.append(e.el('tspan',dict(x=x,y=baseline+index*step),line+(' ' if index<len(lines)-1 else '')))
        header_nodes.append(node)
    title_boxes=[title_face.getbbox(line,anchor='ls') for line in title_lines]
    scope_boxes=[face.getbbox(line,anchor='ls') for line in scope_lines]
    compact=(len(title_lines)==len(scope_lines)==1 and
             title_face.getlength(strings[0])+face.getlength(strings[1])+12<=width-16)
    title_step=max(title_size*1.3,title_size+4)
    baseline=6+max(-min(box[1] for box in title_boxes),-min(box[1] for box in scope_boxes) if compact else 0)
    header(strings[0],title_lines,display,title_size,True,8,baseline,title_step)
    bottom=baseline+(len(title_lines)-1)*title_step+max(box[3] for box in title_boxes)
    if compact:
        header(strings[1],scope_lines,body,size,False,width-8,baseline,line_step,'end')
        bottom=max(bottom,baseline+max(box[3] for box in scope_boxes))
    else:
        baseline=bottom+6-min(box[1] for box in scope_boxes)
        header(strings[1],scope_lines,body,size,False,8,baseline,line_step)
        bottom=baseline+(len(scope_lines)-1)*line_step+max(box[3] for box in scope_boxes)
    caption_boxes=[face.getbbox(line,anchor='ls') for line in caption_lines]
    baseline=bottom+6-min(box[1] for box in caption_boxes)
    header(strings[2],caption_lines,body,size,False,8,baseline,line_step)
    header_height=math.ceil(baseline+(len(caption_lines)-1)*line_step+max(box[3] for box in caption_boxes)+8)
    plot_x,plot_y=8.,float(header_height);plot_height=height-header_height-8

    def inline_fits(label,pair,box):
        if not pair:return False
        _,_,w,h=box
        faces=[bold_face if text==label else face for text in pair]
        bounds=[font.getbbox(text,anchor='ls') for font,text in zip(faces,pair)]
        text_height=max(-bound[1] for bound in bounds)+(len(pair)-1)*line_step+max(bound[3] for bound in bounds)
        return (max(font.getlength(text) for font,text in zip(faces,pair))+2*padding<=w and
                text_height+2*padding<=h)

    def partition(heights,columns):
        # Consecutive record groups keep a natural key reading order. Dynamic
        # programming minimizes the tallest measured key column.
        prefix=[0.]
        for value in heights:prefix.append(prefix[-1]+value)
        table={(0,0):(0.,[])}
        for count in range(1,columns+1):
            for end in range(count,len(heights)+1):
                options=[(max(table[(count-1,start)][0],prefix[end]-prefix[start]),
                          table[(count-1,start)][1]+[(start,end)])
                         for start in range(count-1,end) if (count-1,start) in table]
                if options:table[(count,end)]=min(options,key=lambda item:item[0])
        return table[(columns,len(heights))]

    layouts=[]
    for columns in range(1,min(len(rows),int(policy.get('treemap_key_max_columns',3)))+1):
        cell_width=max(max((face.getlength(text) for text in legend),default=0)+22 for _,legend in entries)
        for _ in range(len(rows)+1):
            key_width=columns*cell_width+8*(columns-1)
            plot_width=width-key_width-30
            if plot_width<100 or plot_height<80:break
            tiles=r.charts.binary_treemap(rows,plot_x,plot_y,plot_width,plot_height,value_field)
            boxes={str(row[label_field]):(x,y,w,h) for row,x,y,w,h in tiles}
            inside=[inline_fits(label,pair,boxes[label]) for label,(pair,_) in zip(labels,entries)]
            needed=max([cell_width,*[sum(face.getlength(text) for text in pair)+30
                for (pair,_),is_inline in zip(entries,inside) if pair and not is_inline]])
            if needed>cell_width+.01:cell_width=needed;continue
            heights=[((bool(pair) and not is_inline)+len(legend))*line_step+5
                     for (pair,legend),is_inline in zip(entries,inside)]
            key_height,parts=partition(heights,columns)
            if key_height<=plot_height:
                layouts.append(dict(plot_width=plot_width,tiles=tiles,inside=inside,columns=columns,
                    cell_width=cell_width,parts=parts,key_height=key_height,
                    score=(-plot_width*plot_height,-sum(inside),columns)))
            break
    if not layouts:
        raise ChartFitError('The complete treemap and its original category/value strings exceed this surface.')
    layout=min(layouts,key=lambda value:value['score']);plot_width=layout['plot_width']
    if any(layout['inside']):
        mapping,label_ink,trace=_backed_label_colors(mapping,palette,policy)
    else:label_ink=None;trace=[]
    group = e.el('g', {'data-component': c.id, 'data-chart': 'treemap', 'data-target': q['target'],
        'data-records-sha256': q['records_sha256'], 'data-value-field': value_field, 'data-label-field': label_field})
    group.set('data-treemap-layout',json.dumps(dict(header_height=header_height,compact_header=compact,
        key_columns=layout['columns'],inline_pair_categories=[label for label,inside in zip(labels,layout['inside']) if inside],
        measured_key_height=layout['key_height']),sort_keys=True))
    if trace:group.set('data-backed-label-palette-audit',json.dumps(trace,sort_keys=True))
    for key, value in zip(('x', 'y', 'width', 'height'), (plot_x, plot_y, plot_width, plot_height)):
        group.set('data-plot-' + key, str(value))
    for node in header_nodes:group.append(node)
    tile_boxes={}
    for row, x, y, tile_width, tile_height in layout['tiles']:
        index = next(index for index, original in enumerate(rows) if original is row)
        label = labels[index]
        tile_boxes[label]=(x,y,tile_width,tile_height)
        mark = e.el('rect', dict(x=x, y=y, width=tile_width, height=tile_height,
            fill=mapping[label], **{'data-chart-style': 'treemap-canonical'}))
        _record(mark, index, row, label); group.append(mark)
    key_positions={}
    for column,(start,end) in enumerate(layout['parts']):
        cursor=plot_y+size
        for index in range(start,end):
            key_positions[index]=(plot_x+plot_width+18+column*(layout['cell_width']+8),cursor)
            pair,legend=entries[index]
            cursor+=((bool(pair) and not layout['inside'][index])+len(legend))*line_step+5
    for index,(label,(pair,legend)) in enumerate(zip(labels,entries)):
        key_x,cursor=key_positions[index]
        entry = e.el('g', {'data-category-key': label})
        group.append(entry)
        entry.append(e.el('rect', dict(x=key_x, y=cursor-size+2, width=8, height=8, fill=mapping[label])))
        if pair and layout['inside'][index]:
            x,y,w,h=tile_boxes[label]
            faces=[bold_face if text==label else face for text in pair]
            bounds=[font.getbbox(text,anchor='ls') for font,text in zip(faces,pair)]
            top=max(-bound[1] for bound in bounds)
            ink_height=top+(len(pair)-1)*line_step+max(bound[3] for bound in bounds)
            baseline=y+(h-ink_height)/2+top
            for line,text in enumerate(pair):
                _text(entry,text,x+w/2,baseline+line*line_step,size,body,label_ink,text==label,anchor='middle')
                entry[-1].set('data-fixed-ink','true');entry[-1].set('data-backed-label','true')
                entry[-1].set('data-treemap-inline-label','true')
        elif pair:
            _text(entry, pair[0], key_x + 14, cursor, size, body, palette['ink_hex'])
            if len(pair) > 1:
                _text(entry, pair[1], key_x+layout['cell_width']-8, cursor, size, body, palette['ink_hex'], anchor='end')
            cursor += line_step
        for text in legend:
            _text(entry, text, key_x + 14, cursor, size, body, palette['ink_hex'])
            cursor += line_step
        cursor += 5
    return group, mapping


def render(c, width, height, policy, palette):
    """Return ``(native_svg_group, audit)`` for the exact requested surface."""
    if not c.chart or c.chart.get('kind') not in SUPPORTED_KINDS:
        raise ValueError('Unsupported selected chart type; no chart-type fallback is permitted.')
    if not c.chart.get('records'):
        raise ValueError('Native chart reflow requires canonical records.')
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0
           for value in (width, height)):
        raise ValueError('Chart surface dimensions must be finite positive pixels.')
    palette = _palette(palette)
    renderer = _bar if c.chart['kind'] == 'horizontal-bar' else _treemap if c.chart['kind'] == 'treemap' else _line_or_bubble
    group, mapping = renderer(c, float(width), float(height), policy, palette)
    group.set('data-standard-reflow', c.chart['kind'])
    group.set('data-surface-width', str(width)); group.set('data-surface-height', str(height))
    group.set('data-category-color-map', json.dumps(mapping, sort_keys=True))
    if Counter(e.norm(''.join(node.itertext())) for node in group.iter() if e.tag(node) == 'text') != Counter(c.chart['strings']):
        raise ValueError('Canonical chart reflow changed original displayed words or formatted values.')
    audit = verify(c, group)
    if not audit['passed']:
        raise ValueError('Independent canonical chart verification failed: ' + str(audit))
    labels = measure_labels(group, width, height)
    if not labels['passed']:
        raise ChartFitError('Complete native chart labels would clip or overlap on this surface: ' + str(labels))
    audit.update(width=float(width), height=float(height), category_color_mapping=mapping,
                 typography_uniformly_scaled=False, chart_type_fallback_used=False,
                 measured_labels=labels,
                 renderer_implementation_sha256=e.sha(Path(__file__).read_bytes()),
                 native_chart_library_sha256=e.sha(Path(r.charts.__file__).read_bytes()))
    return group, audit


def verify(c, group):
    """Recompute value geometry and canonical payload membership independently."""
    q = c.chart; kind = q['kind']; checks = []
    strings = Counter(e.norm(''.join(node.itertext())) for node in group.iter() if e.tag(node) == 'text')
    checks.append(strings == Counter(q['strings']))
    checks.append(group.get('data-standard-reflow') == kind)
    checks.append(group.get('data-records-sha256') == e.sha(e.canonical(q['records'])))
    expected_rows = r.ordered_records(c) if kind in ('line', 'bubble') else q['records']
    marks = [node for node in group.iter() if node.get('data-canonical-record-index') is not None]
    checks.append(len(marks) == len(expected_rows))
    indices = []
    for mark in marks:
        try:
            index = int(mark.get('data-canonical-record-index')); row = expected_rows[index]
            payload = json.loads(next(node.text for node in mark if e.tag(node) == 'metadata'))
            checks.append(payload == row and mark.get('data-canonical-record-sha256') == e.sha(e.canonical(row)))
            indices.append(index)
        except (ValueError, IndexError, StopIteration, TypeError):
            checks.append(False)
    checks.append(sorted(indices) == list(range(len(expected_rows))))
    detail = {}
    try:
        x, y, width, height = [float(group.get('data-plot-' + key)) for key in ('x', 'y', 'width', 'height')]
        if kind in ('line', 'bubble'):
            detail = r.verify(c, group)
            checks.append(detail['passed'])
            if kind == 'bubble':
                for index, (mark, row) in enumerate(zip(marks, expected_rows)):
                    labels = [node for node in group.iter() if node.get('data-canonical-value-label-index') == str(index)]
                    checks.append(len(labels) == 1 and e.norm(''.join(labels[0].itertext())) ==
                                  r.charts.format_number(row[q['reflow_context']['fields']['value_field']], 1))
                    if labels:
                        checks.append(abs(float(labels[0].get('x')) - float(mark.get('cx'))) < .02 and
                                      abs(float(labels[0].get('y')) - float(mark.get('cy'))) <= max(6., float(mark.get('r')) / 2))
        elif kind == 'horizontal-bar':
            lo, hi = q['domain']; zero = x + (0-lo)/(hi-lo)*width
            texts = [node for node in group if e.tag(node) == 'text']
            for index, (mark, row) in enumerate(zip(marks, expected_rows)):
                endpoint = x + (float(row[q['value_field']])-lo)/(hi-lo)*width
                checks.append(abs(float(mark.get('x'))-min(zero, endpoint)) < 1e-6 and
                              abs(float(mark.get('width'))-abs(endpoint-zero)) < 1e-6)
                center = y + (index + .5) * height / len(expected_rows)
                label, value = texts[6+index*2:8+index*2]
                checks.append(e.norm(''.join(label.itertext())) == q['labels'][index] and
                              e.norm(''.join(value.itertext())) == q['values'][index])
                checks.append(abs(float(mark.get('y'))+float(mark.get('height'))/2-center) < 1e-6 and
                              abs(float(label.get('y'))-center-float(label.get('font-size'))*.32) < 1e-6 and
                              abs(float(value.get('y'))-center-3.2) < 1e-6)
        elif kind == 'treemap':
            total = sum(float(row[q['value_field']]) for row in expected_rows)
            boxes = []
            for mark in marks:
                index = int(mark.get('data-canonical-record-index')); row = expected_rows[index]
                a, b, w, h = [float(mark.get(key)) for key in ('x', 'y', 'width', 'height')]
                checks.append(abs((w*h)/(width*height)-float(row[q['value_field']])/total) < 1e-8)
                checks.append(a >= x-1e-6 and b >= y-1e-6 and a+w <= x+width+1e-6 and b+h <= y+height+1e-6)
                boxes.append((a, b, w, h))
            checks.append(abs(sum(w*h for _, _, w, h in boxes)-width*height) < 1e-5)
            checks.extend(max(0, min(a+w, c+j)-max(a, c))*max(0, min(b+h, d+k)-max(b, d)) < 1e-6
                          for index, (a, b, w, h) in enumerate(boxes) for c, d, j, k in boxes[index+1:])
            keys = {str(row[q['label_field']]): row for row in expected_rows}
            entries = [node for node in group if e.tag(node) == 'g' and node.get('data-category-key')]
            checks.append(len(entries) == len(expected_rows))
            for entry in entries:
                key = entry.get('data-category-key'); row = keys[key]
                value = r.charts.format_number(row[q['value_field']]) + r.charts.unit_for_field(q['value_field'])
                allowed = {key, value, key + ' ' + value}
                checks.append(all(e.norm(''.join(node.itertext())) in allowed for node in entry if e.tag(node) == 'text'))
                tile=next(mark for mark in marks if mark.get('data-category-key')==key)
                tx,ty,tw,th=[float(tile.get(name)) for name in ('x','y','width','height')]
                for node in entry:
                    if node.get('data-treemap-inline-label')!='true':continue
                    checks.append(node.get('data-fixed-ink')=='true' and node.get('data-backed-label')=='true')
                    checks.append(abs(float(node.get('x'))-(tx+tw/2))<1e-6 and
                                  ty<=float(node.get('y'))<=ty+th)
    except (TypeError, ValueError, ZeroDivisionError, KeyError):
        checks.append(False)
    return dict(passed=all(checks), kind=kind, canonical_record_count=len(expected_rows),
        rendered_record_count=len(marks), displayed_strings_unchanged=strings == Counter(q['strings']),
        canonical_records_sha256=e.sha(e.canonical(q['records'])),
        canonical_geometry_and_payloads_verified=all(checks), detail=detail)


renderer = render
