"""Written art direction grounded in the existing record theme; zero LLM calls."""
from copy import deepcopy
import json
from pathlib import Path
from common import read,write,sha

def build_art_direction(cache,plan,outdir):
    folder=Path(outdir);folder.mkdir(parents=True,exist_ok=True)
    old=read(cache['art_direction_path']);palette=deepcopy(old['palette'])
    # The existing topic-specific archival paper already provides a warm base.
    # The renderer audits/tones accidental pure-white highlights separately.
    paper=palette.get('paper_hex','#F8F3E8')
    direction=dict(schema='riskscribe.expanded_editorial_art_direction.v1',
        source_theme_path=cache['art_direction_path'],source_theme_sha256=sha(cache['art_direction_path']),
        topic=old['topic'],scene=old['hero_scene'],subjects=deepcopy(old.get('subjects',[])),
        prohibited_claims=deepcopy(old.get('prohibited_claims',[])),palette=palette,
        art_style='cohesive watercolor and gouache editorial magazine spread on visible cold-press archival paper',
        stage_mode=plan['stage_mode'],scenic_box=plan['scenic_box'],
        scenic_fraction=plan['scenic_fraction'],canvas=[plan['width'],plan['height']],
        theme_llm_calls=0,image_jobs=1,masked_edits=0,vlm_reviews=0)
    write(folder/'art_direction.json',direction)
    stage=plan['scenic_box'];w,h=plan['width'],plan['height']
    zones=[dict(id=row['component_id'],box=row.get('new_box',row['box']),role=row['role']) for row in plan['components']]
    placement=(
        'The panoramic hero occupies the upper scenic stage. The title sits at the very top in quiet, sunlit warm sky/mist. '
        'Below that title, give the thematic panorama a broad uninterrupted stage; dissolve its lower edge into the archival data paper using organic mist and translucent washes.'
        if plan['stage_mode']=='top_hero_bleed' else
        'The data spread occupies the upper page. Anchor it with a lush full-width panoramic watercolor scene across the entire lower scenic stage. '
        'Its upper canopy, waves or horizon dissolve naturally upward into the outside margins using mist and translucent washes, with no horizontal divider.'
    )
    prompt=(
        'Use case: illustration-story\nAsset type: artwork-only expanded editorial infographic spread\n'
        'Input image 1: structural layout blueprint ONLY; it is not an existing artwork and not a design style to reproduce.\n'
        f'Create ONE complete, opaque {w} by {h} page as {direction["art_style"]}.\n'
        f'Topic: {direction["topic"]}. Thematic scenery: {direction["scene"]}\n'
        'Grounded subjects: '+json.dumps([s['description'] for s in direction['subjects']],ensure_ascii=False)+'\n'
        f'Archival paper base: {paper}. Palette: '+json.dumps(palette,ensure_ascii=False)+'\n'
        +placement+'\n'
        f'The exact full-width scenic allocation is [x,y,width,height]={stage}, approximately {100*plan["scenic_fraction"]:.1f}% of final page height. '
        'Give this area real atmospheric depth, thematic detail and a confident foreground/middle-distance/background composition, not a token strip.\n'
        'The ENTIRE sheet, including behind every native chart and paragraph, is continuous richly textured warm archival watercolor paper, '
        'with visible fine cold-press grain, tinted cream/parchment or a very pale atmospheric theme wash. '
        'Reading-paper relative luminance should be approximately 0.88 to 0.94. NEVER pure white #FFFFFF anywhere, including highlights. '
        'Use warm cream highlights. The data region must feel like a painted museum or magazine print, not a white dashboard.\n'
        'Interpret the guide colors as drafting annotations. Never copy their rectangles, boundaries, or graphic appearance. '
        'Guide legend: '+json.dumps(plan.get('blueprint',{}).get('colors',{}),ensure_ascii=False)+'. '
        'There are NO pasted cards, NO UI panels, NO white boxes, NO box borders, NO sticker halos, NO whitening clouds and NO geometric horizontal division. '
        'The paper is one continuous material surface. Scenic imagery dissolves seamlessly into the reading paper with translucent watercolor, mist and natural irregular edges.\n'
        'Inside EVERY marked text/chart footprint paint ONLY calm clean low-variance paper wash with fine grain. '
        'No high-contrast scenery or objects may enter these footprints or their small safety margins. '
        'Gently vary the paper tone without outlines or card shapes. These footprints will receive immutable real vector text and charts later.\n'
        'Carry delicate low-contrast thematic brushwork, atmospheric washes, foliage tips and fine hand-painted accents through the outer left/right/top/bottom margins '
        'and unused data-area corners. Keep these storytelling echoes connected to the main panorama and outside all reading footprints. '
        'Do not concentrate all interest in the hero while leaving a sterile blank data sheet.\n'
        'Strict rule: ZERO painted text, ZERO letters, ZERO numbers, ZERO labels, ZERO axes, ZERO charts, ZERO fake graphs, ZERO tables, ZERO diagrams, ZERO logos or watermarks. '
        'Never reproduce original content or chart marks from the blueprint. All human/object groupings are illustrative and uncounted, never rows of symbols or quantitative encodings.\n'
        'Source-grounded prohibitions: '+json.dumps(direction['prohibited_claims'],ensure_ascii=False)+'\n'
        'Native reading footprints (coordinates only; these labels are instructions and MUST NOT be painted): '+json.dumps(zones,separators=(',',':'))+'\n'
    )
    (folder/'image_prompt.txt').write_text(prompt,encoding='utf-8')
    return direction
