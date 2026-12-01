"""Deterministic finite search over verified reference trees only."""
import itertools
import math
from copy import deepcopy
from functools import lru_cache
from .render import item_plan, header_plan, footer_plan, validate_item, overlaps, canonical_hash, PRESENTATION_POLICY
from .templates import SUPPORTED_ORGANIZATIONS

CONFIG = {'version':'finite-slicing-v7-title-and-content-only',
          'presentation_policy':dict(PRESENTATION_POLICY),
          'reference_search':'all_compatible_templates', 'early_feasible_batch_stop':False,
          'width_profiles':['reference','equal','visual_emphasis'],
          'chart_scales':[1.0,1.4], 'assignment_limit':32,
          'grid_units':2, 'minimum_chart_label_font':18,
          'target_box_occupancy':.78, 'shape_tolerance':.01}


ALLOWED_CANVASES = ((1600, 1200), (1200, 1600))
CONFIG['allowed_canvas_sizes'] = [list(size) for size in ALLOWED_CANVASES]
CONFIG['supported_reference_organizations'] = list(SUPPORTED_ORGANIZATIONS)


class CanvasPolicyError(ValueError):
    """Declared dimensions violate the fixed two-orientation canvas policy."""

    def __init__(self, width, height):
        self.details = {
            'code': 'UNSUPPORTED_CANVAS',
            'received': {'width': width, 'height': height},
            'allowed': [{'width': w, 'height': h} for w, h in ALLOWED_CANVASES],
            'message': 'Use exactly 1600x1200 landscape or 1200x1600 portrait pixels.',
        }
        super().__init__(self.details['message'])


def leaves(tree):
    if tree['kind']=='slot':
        return [tree]
    return [s for c in tree['children'] for s in leaves(c)]


def requested_organization(case):
    """Compatibility accessor: only a one-category restriction has a requested category."""
    policy = layout_policy(case)
    allowed = policy["allowed_reference_organizations"]
    return allowed[0] if policy["selection_mode"] == "restricted" and len(allowed) == 1 else None


def layout_policy(case):
    """Validate selection policy, retaining legacy low-level fixtures for replay."""
    request = case.get("layout_request")
    if request is None:
        return {"selection_mode": "automatic", "allowed_reference_organizations": None}
    if not isinstance(request, dict):
        raise ValueError("layout_request must be an object")
    if "selection_mode" not in request:
        if set(request) != {"reference_organization", "coverage_design"}:
            raise ValueError("layout_request requires reference_organization and coverage_design for a legacy fixture")
        organization = request["reference_organization"]
        if organization not in SUPPORTED_ORGANIZATIONS:
            raise ValueError("Requested reference organization must be one of the five supported categories; unknown is an abstention")
        if request["coverage_design"] != "balanced_development_pilot":
            raise ValueError("Unsupported category coverage design")
        return {"selection_mode": "restricted", "allowed_reference_organizations": [organization]}
    if set(request) != {"selection_mode", "allowed_reference_organizations"}:
        raise ValueError("layout_request requires selection_mode and allowed_reference_organizations")
    mode, allowed = request["selection_mode"], request["allowed_reference_organizations"]
    if mode == "automatic":
        if allowed is not None:
            raise ValueError("automatic selection requires allowed_reference_organizations=null")
        return {"selection_mode": mode, "allowed_reference_organizations": None}
    if mode != "restricted":
        raise ValueError("selection_mode must be automatic or restricted")
    if not isinstance(allowed, list) or not allowed or any(not isinstance(v, str) for v in allowed):
        raise ValueError("restricted selection requires nonempty allowed_reference_organizations")
    if len(set(allowed)) != len(allowed) or not set(allowed) <= set(SUPPORTED_ORGANIZATIONS):
        raise ValueError("allowed_reference_organizations must be unique supported categories; unknown is an abstention")
    return {"selection_mode": mode, "allowed_reference_organizations": [v for v in SUPPORTED_ORGANIZATIONS if v in allowed]}


def allowed_reference_organizations(case):
    """Return the actual allowed set in the frozen category order."""
    allowed = layout_policy(case)["allowed_reference_organizations"]
    return tuple(SUPPORTED_ORGANIZATIONS if allowed is None else allowed)


def reference_candidate_inventory(case, templates):
    """Count candidates without treating absent, incompatible and unsearched as failures."""
    allowed = set(allowed_reference_organizations(case))
    inventory = {category: {"category": category, "allowed": category in allowed,
                            "template_count": 0, "slot_count_compatible": 0,
                            "assignment_compatible": 0, "compatible_template_ids": []}
                 for category in SUPPORTED_ORGANIZATIONS}
    seen = set()
    for template in templates:
        if template["id"] in seen:
            raise ValueError("Reference template IDs must be unique")
        seen.add(template["id"])
        category = template["organization"]
        if category not in inventory:
            raise ValueError("Reference template has unsupported source organization")
        row = inventory[category]
        row["template_count"] += 1
        if len(template["slots"]) != len(case["content"]):
            continue
        row["slot_count_compatible"] += 1
        if not assignments(case, template["tree"]):
            continue
        row["assignment_compatible"] += 1
        row["compatible_template_ids"].append(template["id"])
    for row in inventory.values():
        row["compatible_template_ids"].sort()
    return list(inventory.values())


def _candidate_summary(solution):
    score, layout, _, _ = solution
    return {"template_id": layout["template_id"], "reference_id": layout["reference_id"],
            "category": layout["reference_organization"], "objective": deepcopy(layout["objective"]),
            "objective_vector": list(score[:3]),
            "body_font_size": layout["body_font_size"], "width_profile": layout["width_profile"],
            "chart_scale": layout["chart_scale"], "slot_binding": deepcopy(layout["slot_binding"]),
            "stable_tie_key": [score[3], list(score[4]), score[5], score[6]]}


def _category_comparison(case, inventory, trace, solutions, ranked_ids, blocked=None):
    """Compare category minima only after shared verification, with an auditable search scope."""
    reference_trace = [row for row in trace if row["branch"] == "reference"]
    tested = {row["template_id"] for row in reference_trace}
    expected = {tid for row in inventory if row["allowed"] for tid in row["compatible_template_ids"]}
    category_winners = []
    categories = []
    for base in inventory:
        row = deepcopy(base)
        evaluated = [entry for entry in reference_trace if entry["category"] == row["category"]]
        eligible_solutions = [s for s in solutions if s[1]["branch"] == "reference" and s[1]["reference_organization"] == row["category"]]
        best = min(eligible_solutions, key=lambda s: s[0]) if eligible_solutions else None
        if best:
            category_winners.append(best)
        row.update(evaluated_template_count=len(evaluated),
                   feasible_template_count=sum(entry["status"] == "FEASIBLE" for entry in evaluated),
                   tested_variant_count=sum(entry["trials"] for entry in evaluated),
                   dominated_font_variant_count=sum(entry["dominated_font_variants_skipped"] for entry in evaluated),
                   best_candidate=_candidate_summary(best) if best else None)
        failures = {}
        for entry in evaluated:
            for reason, count in entry["failure_reasons"].items():
                failures[reason] = failures.get(reason, 0) + count
        row["failure_reasons"] = dict(sorted(failures.items()))
        complete = (blocked is None and set(row["compatible_template_ids"]) <= tested)
        row["search_complete"] = complete if row["allowed"] else None
        if not row["allowed"]:
            status = "EXCLUDED_BY_POLICY"
        elif blocked:
            status = blocked
        elif not row["template_count"]:
            status = "NO_REFERENCE_TEMPLATES"
        elif not row["slot_count_compatible"]:
            status = "NO_SLOT_COUNT_COMPATIBLE_TEMPLATE"
        elif not row["assignment_compatible"]:
            status = "NO_VALID_CONTENT_ASSIGNMENT"
        elif not complete:
            status = "SEARCH_INCOMPLETE"
        elif best:
            status = "FEASIBLE"
        else:
            status = "NO_VERIFIED_FIT_IN_SUPPORTED_OPTIONS"
        row["status"] = status
        categories.append(row)
    category_winners.sort(key=lambda s: s[0])
    winner = category_winners[0] if category_winners else None
    runner = category_winners[1] if len(category_winners) > 1 else None
    objective_names = ["font_degradation", "occupancy_error", "reference_deformation"]
    delta = {key: round(runner[0][j] - winner[0][j], 8) for j, key in enumerate(objective_names)} if runner else None
    first_difference = next((key for key in objective_names if delta[key] != 0), None) if delta else None
    complete = blocked is None and expected == tested
    policy = layout_policy(case)
    return {"schema": "riskscribe_category_comparison_v1", "case_id": case["case_id"],
            "content_sha256": canonical_hash(case), "selection_mode": policy["selection_mode"],
            "allowed_reference_organizations": policy["allowed_reference_organizations"],
            "categories": categories, "search_complete": complete,
            "selected_reference_organization": winner[1]["reference_organization"] if winner else None,
            "selected_candidate": _candidate_summary(winner) if winner else None,
            "runner_up_category": runner[1]["reference_organization"] if runner else None,
            "runner_up_candidate": _candidate_summary(runner) if runner else None,
            "objective_delta": delta, "objective_delta_direction": "runner_up_minus_selected; components are lexicographic, not summed",
            "decision_component": first_difference if runner and first_difference else ("stable_tie_key" if runner else None),
            "objective_order": objective_names,
            "stable_tie_rule": ["template_id", "assignment_item_indices", "width_profile", "chart_scale"],
            "objective_tied_category_count": sum(s[0][:3] == winner[0][:3] for s in category_winners) if winner else 0,
            "search_manifest": {"policy": "all_assignment_compatible_templates_in_allowed_categories",
                                "expected_template_ids": sorted(expected), "ranked_template_ids": list(ranked_ids),
                                "evaluated_template_ids": [row["template_id"] for row in reference_trace],
                                "not_evaluated_template_ids": sorted(expected - tested),
                                "unexpected_evaluated_template_ids": sorted(tested - expected),
                                "expected_template_count": len(expected), "evaluated_template_count": len(tested),
                                "reference_search_complete": complete,
                                "assignment_limit_per_template": CONFIG["assignment_limit"],
                                "width_profiles": list(CONFIG["width_profiles"]),
                                "chart_scales": list(CONFIG["chart_scales"]),
                                "body_font_sizes": sorted(set(case["typography"]["body_font_sizes"]), reverse=True),
                                "font_pruning": "smaller fonts skipped only after this template has a verified solution at a larger font",
                                "tested_variant_count": sum(row["trials"] for row in reference_trace),
                                "dominated_font_variant_count": sum(row["dominated_font_variants_skipped"] for row in reference_trace),
                                "early_feasible_batch_stop": False,
                                "blocked_reason": blocked},
            "claim_scope": "Best verified candidate under the declared finite search and unchanged lexicographic objective; source category provenance, not certified output style or human preference.",
            "generated_category_certified": False}


def _central_transfer(template, binding, boxes):
    contract = template.get("central_visual_contract")
    if contract is None:
        return None
    return {
        "source_reference_id": template["reference_id"],
        "source_organization": template["organization"],
        "central_slot_id": contract["central_slot_id"],
        "central_content_id": binding[contract["central_slot_id"]]["id"],
        "source_scaffold": deepcopy(contract["source_scaffold"]),
        "source_visual_bbox_xyxy": contract["source_visual_bbox_xyxy"],
        "scaffold_visual_iou": contract["scaffold_visual_iou"],
        "relations": [{"slot_id": r["slot_id"], "content_id": binding[r["slot_id"]]["id"],
                       "relation": r["relation"]} for r in contract["relations"]],
        "permitted_semantic_edit": contract["permitted_semantic_edit"],
        "source_artwork_reused": False, "generated_illustration_claimed": False,
        "generated_category_certified": False,
    }


def _central_transfer_errors(case, transfer, boxes):
    if transfer is None:
        return []
    kinds = {i["id"]: i["kind"] for i in case["content"]}
    cid = transfer["central_content_id"]
    if kinds.get(cid) != "chart" or cid not in boxes:
        return ["central_visual_anchor_requires_chart"]
    cx, cy, cw, ch = boxes[cid]
    errors = []
    for relation in transfer["relations"]:
        if relation["content_id"] not in boxes:
            errors.append("central_visual_relation_missing_content")
            continue
        x, y, w, h = boxes[relation["content_id"]]
        valid = {"left_of": x+w <= cx+.01, "right_of": x >= cx+cw-.01,
                 "above": y+h <= cy+.01, "below": y >= cy+ch-.01}
        if not valid.get(relation["relation"], False):
            errors.append("central_visual_source_side_relation_violated")
    if not {"left_of", "right_of"} <= {r["relation"] for r in transfer["relations"]}:
        errors.append("central_visual_requires_both_annotation_sides")
    return sorted(set(errors))


def validate_manifest(case):
    requested_organization(case)
    if 'content_manifest_sha256' in case:
        unlocked={k:v for k,v in case.items() if k!='content_manifest_sha256'}
        if canonical_hash(unlocked)!=case['content_manifest_sha256']:
            raise ValueError('Content manifest hash mismatch; changes require explicit re-freezing')
    # Story roles are semantic bindings. 'sources' binds preserved provenance
    # metadata; it does not require a visible source panel or layout box.
    roles={'hook_situation','evidence','context','action','source'}
    if set(case['story_roles'])!=roles:
        raise ValueError('Exactly the five RiskScribe story roles are required')
    ids=[i['id'] for i in case['content']]
    if len(set(ids))!=len(ids) or set(ids)&{'title','sources'}:
        raise ValueError('Duplicate or reserved content ID')
    legal=set(ids)|{'title','sources'}
    bound_list=[v for values in case['story_roles'].values() for v in values]
    if len(bound_list)!=len(set(bound_list)):
        raise ValueError('Each item must belong to exactly one story role')
    bound=set(bound_list)
    if bound!=legal or any(not v for v in case['story_roles'].values()):
        raise ValueError('Story role binding is incomplete or references absent content')
    for a,b in case.get('relationships',{}).get('reading_order',[]):
        if a not in ids or b not in ids or a==b:
            raise ValueError('Invalid body reading-order edge')
    for group in case.get('relationships',{}).get('groups',[]):
        if not set(group)<=set(ids):
            raise ValueError('Group references absent item')
    for item in case['content']:
        if item['kind']=='chart':
            if item.get('chart_type') not in {'bar','line','scatter','donut'}:
                raise ValueError('Missing or unsupported chart type; run Step2 chart selection and preserve its locked result')
            if 'table_sha256' in item and canonical_hash(item['table'])!=item['table_sha256']:
                raise ValueError('Chart table hash mismatch')
            if not item['table']['rows']:
                raise ValueError('Empty table')
    width, height = case['canvas']['width'], case['canvas']['height']
    if type(width) is not int or type(height) is not int or (width, height) not in ALLOWED_CANVASES:
        raise CanvasPolicyError(width, height)
    return True


def assignments(case,tree):
    slots=leaves(tree)
    items=case['content']
    if len(slots)!=len(items):
        return []
    if len(items)>8:
        raise ValueError('v1 supports at most eight body units')
    pairs=case.get('relationships',{}).get('reading_order',[])
    groups=case.get('relationships',{}).get('groups',[])
    # A complete, independently checked chain has exactly one linear extension.
    # Story metadata alone never narrows the general partial-order search.
    design=case.get('story_design',{})
    chain=design.get('reading_sequence') if isinstance(design,dict) else None
    item_ids=[i['id'] for i in items]
    full_chain=(isinstance(chain,list) and all(isinstance(k,str) for k in chain)
                and len(chain)==len(items) and len(set(chain))==len(items)
                and set(chain)==set(item_ids)
                and pairs==[[a,b] for a,b in zip(chain,chain[1:])])
    if full_chain:
        assert isinstance(chain,list)  # Established by the full_chain guard.
        item_index={key:i for i,key in enumerate(item_ids)}
        permutations=(tuple(item_index[key] for key in chain),)
    else:
        permutations=itertools.permutations(range(len(items)))
    candidates=[]
    for perm in permutations:
        if any(s.get('required_kind') and items[i]['kind'] != s['required_kind'] for s,i in zip(slots,perm)):
            continue
        positions={items[i]['id']:j for j,i in enumerate(perm)}
        if any(positions[a]>=positions[b] for a,b in pairs):
            continue
        if any(max(positions[i] for i in g)-min(positions[i] for i in g)+1!=len(g) for g in groups if g):
            continue
        mismatch=sum(1 for s,i in zip(slots,perm) if s.get('role','flex') not in ('flex','mixed', 'visual' if items[i]['kind']=='chart' else 'text'))
        candidates.append((mismatch,perm))
    return [p for _,p in sorted(candidates)[:CONFIG['assignment_limit']]]


def widths_for(tree,width,gap,profile,binding):
    children=tree['children']
    n=len(children)
    available=width-gap*(n-1)
    if available<=0:
        raise ValueError('Gaps consume available width')
    if profile=='equal':
        weights=[1]*n
    elif profile=='visual_emphasis':
        weights=[1.65 if any(binding[s['slot_id']]['kind']=='chart' for s in leaves(c)) else 1 for c in children]
    else:
        weights=tree.get('weights') or [c.get('anchor',[0,0,1,1])[2] for c in children]
    if len(weights)!=n or min(weights)<=0:
        raise ValueError('Invalid reference split weights')
    widths=[math.floor(available*v/sum(weights)/2)*2 for v in weights[:-1]]
    widths.append(available-sum(widths))
    return widths


class Planner:
    def __init__(self,case):
        validate_manifest(case)
        self.case=case
        self.cache={}
        self.head=header_plan(case)
        self.foot=footer_plan(case)
        self.margin=case['canvas'].get('margin',48)
        self.gap=case['canvas'].get('gap',24)
        self.width=case['canvas']['width']-2*self.margin
        self.y=self.margin+self.head['height']+self.gap
        self.height=case['canvas']['height']-self.margin-self.y

    def measured(self,item,width,font,scale):
        key=(item['id'],width,font,scale)
        if key not in self.cache:
            try:
                p=item_plan(item,width,font,scale)
                errors=validate_item(p)
                self.cache[key]=p if not errors else ValueError(','.join(errors))
            except ValueError as exc:
                self.cache[key]=exc
        p=self.cache[key]
        if isinstance(p,Exception):
            raise p
        return p

    def arrange(self,tree,binding,font,profile,scale):
        boxes,plans={},{}
        def visit(node,x,y,width):
            if node['kind']=='slot':
                item=binding[node['slot_id']]
                plan=self.measured(item,width,font,scale)
                boxes[item['id']]=[x,y,width,plan['height']]
                plans[item['id']]=plan
                return plan['height']
            if node['kind']=='vstack':
                yy=y
                for child in node['children']:
                    yy+=visit(child,x,yy,width)+self.gap
                return yy-y-self.gap
            xx=x
            heights=[]
            for child,ww in zip(node['children'],widths_for(node,width,self.gap,profile,binding)):
                heights.append(visit(child,xx,y,ww))
                xx+=ww+self.gap
            return max(heights)
        required=visit(tree,self.margin,self.y,self.width)
        if required>self.height+.01:
            raise ValueError('Required body height exceeds available canvas')
        for group in self.case.get('relationships',{}).get('groups',[]):
            for a,b in zip(group,group[1:]):
                aa,bb=boxes[a],boxes[b]
                dx=max(aa[0]-bb[0]-bb[2],bb[0]-aa[0]-aa[2],0)
                dy=max(aa[1]-bb[1]-bb[3],bb[1]-aa[1]-aa[3],0)
                if math.hypot(dx,dy)>self.gap*2:
                    raise ValueError('Required group is not spatially adjacent')
        boxes['title']=[self.margin,self.margin,self.width,self.head['height']]
        plans.update(title=self.head)
        return boxes,plans,required


def rank_references(case,templates,planner):
    n=len(case['content'])
    ranked=[]
    allowed=set(allowed_reference_organizations(case))
    for t in templates:
        if t['organization'] not in allowed:
            continue
        if len(t['slots'])!=n:
            continue
        aa=assignments(case,t['tree'])
        if not aa:
            continue
        # Optimistic measured capacity cue; failure here is a penalty, not rejection.
        capacity=3.
        for perm in aa[:2]:
            binding={s['slot_id']:case['content'][i] for s,i in zip(leaves(t['tree']),perm)}
            try:
                boxes,plans,needed=planner.arrange(t['tree'],binding,min(case['typography']['body_font_sizes']),'reference',1.0)
                capacity=min(capacity,abs(needed/max(planner.height,1)-.8))
            except ValueError:
                pass
        visual_slots=sum(s.get('role')=='visual' for s in t['slots'])
        chart_count=sum(i['kind']=='chart' for i in case['content'])
        role_cost=abs(visual_slots-chart_count)/n
        aspect=abs(math.log((planner.width/max(planner.height,1))/max(t.get('source_body_aspect_ratio',t['aspect_ratio']),.01)))
        score=round(capacity+.3*role_cost+.2*aspect,8)
        ranked.append((score,t['id'],t))
    ranked.sort(key=lambda v:(v[0],v[1]))
    # Greedy topology/organization diversity among the first 36 compatible refs.
    def signature(node):
        return 'S' if node['kind']=='slot' else node['kind'][0]+'('+','.join(signature(c) for c in node['children'])+')'
    head,tail=ranked[:36],ranked[36:]
    diverse,rest,seen=[],[],set()
    for entry in head:
        key=(entry[2]['organization'],signature(entry[2]['tree']))
        if key in seen:
            rest.append(entry)
        else:
            diverse.append(entry);seen.add(key)
    return diverse+rest+tail


def solve_case(case,templates,reference_ranking=None):
    """Search every compatible reference in scope; compare category minima after verification."""
    policy = layout_policy(case)
    allowed = set(allowed_reference_organizations(case))
    inventory = reference_candidate_inventory(case, templates)
    try:
        planner=Planner(case)
    except CanvasPolicyError as exc:
        comparison = _category_comparison(case, inventory, [], [], [], 'REJECTED_UNSUPPORTED_CANVAS')
        return {'layout': {'case_id': case.get('case_id'),
                           'status': 'REJECTED_UNSUPPORTED_CANVAS', 'branch': None,
                           'content_sha256': canonical_hash(case), 'config': CONFIG,
                           'presentation_policy': dict(PRESENTATION_POLICY),
                           'selection_policy': policy, 'rejection': exc.details,
                           'search': {'ranked_reference_count': 0, 'evaluated_reference_count': 0,
                                      'evaluated_grammar_count': 0, 'reference_only': True,
                                      'reference_search_complete': False}},
                'verification': {'passed': False, 'errors': ['UNSUPPORTED_CANVAS'],
                                 'details': [exc.details]}, 'trace': [], 'plans': {},
                'category_comparison': comparison}
    trace=[]
    solutions=[]
    tested=set()
    preferred=max(case['typography']['body_font_sizes'])
    font_sizes=sorted(set(case['typography']['body_font_sizes']),reverse=True)
    if min(font_sizes)<case['typography'].get('minimum_body_font',20):
        raise ValueError('Font options below declared readable minimum')
    def evaluate(t,source,pre_score=None):
        if source=='reference' and t['organization'] not in allowed:
            raise ValueError('Reference category does not satisfy the requested organization policy')
        aa=assignments(case,t['tree'])
        trials,feasible=0,0
        failures={}
        best=None
        dominated=0
        for font_index,font in enumerate(font_sizes):
            found_at_font=False
            for perm,profile,scale in itertools.product(aa,CONFIG['width_profiles'],CONFIG['chart_scales']):
                trials+=1
                binding={s['slot_id']:case['content'][i] for s,i in zip(leaves(t['tree']),perm)}
                try:
                    boxes,plans,needed=planner.arrange(t['tree'],binding,font,profile,scale)
                    central_transfer=_central_transfer(t,binding,boxes)
                    central_errors=_central_transfer_errors(case,central_transfer,boxes)
                    if central_errors:
                        raise ValueError(','.join(central_errors))
                    occupied=sum(boxes[i['id']][2]*boxes[i['id']][3] for i in case['content'])/(planner.width*planner.height)
                    deformation=0.
                    for slot in leaves(t['tree']):
                        b=boxes[binding[slot['slot_id']]['id']]
                        normalized=[(b[0]-planner.margin)/planner.width,(b[1]-planner.y)/planner.height,b[2]/planner.width,b[3]/planner.height]
                        deformation+=sum(abs(x-y) for x,y in zip(normalized,slot.get('anchor',normalized)))
                    score=(preferred-font,round(abs(occupied-CONFIG['target_box_occupancy']),8),round(deformation/len(aa[0]),8),t['id'],perm,profile,scale)
                    layout={'schema_version':'1.0','case_id':case['case_id'],'status':'FEASIBLE','branch':source,
                            'reference_id':t.get('reference_id'),'template_id':t['id'],'boxes':boxes,
                            'selection_policy':deepcopy(policy),
                            'requested_reference_organization':requested_organization(case),
                            'reference_organization':t.get('organization') if source=='reference' else None,
                            'reference_category_requirement_satisfied':source=='reference' and t['organization'] in allowed,
                            'central_visual_transfer':central_transfer,
                            'generated_category_certified':False,
                            'body_font_size':font,'chart_label_font_size':18,'width_profile':profile,'chart_scale':scale,
                            'reading_sequence':[case['content'][i]['id'] for i in perm],
                            'slot_binding':{s:it['id'] for s,it in binding.items()},
                            'objective':{'font_degradation':preferred-font,'occupancy_error':score[1],'reference_deformation':score[2]},
                            'content_sha256':canonical_hash(case),'config':CONFIG,
                            'presentation_policy':dict(PRESENTATION_POLICY)}
                    check=verify_layout(case,layout,plans)
                    if not check['passed']:
                        raise ValueError(','.join(check['errors']))
                    feasible+=1;found_at_font=True
                    if best is None or score<best[0]:
                        best=(score,layout,plans,check)
                except ValueError as exc:
                    reason=str(exc)
                    failures[reason]=failures.get(reason,0)+1
            # Safe pruning: every smaller font loses to this template's verified larger-font candidate.
            if found_at_font:
                dominated=(len(font_sizes)-font_index-1)*len(aa)*len(CONFIG['width_profiles'])*len(CONFIG['chart_scales'])
                break
        trace.append({'template_id':t['id'],'reference_id':t.get('reference_id'),'branch':source,
                      'category':t.get('organization') if source=='reference' else None,
                      'preliminary_score':pre_score,'assignments_searched':len(aa),'trials':trials,
                      'feasible_variants':feasible,'status':'FEASIBLE' if best else 'NO_SOLUTION_IN_ENUMERATED_OPTIONS',
                      'failure_reasons':dict(sorted(failures.items())),
                      'dominated_font_variants_skipped':dominated,
                      'best_candidate':_candidate_summary(best) if best else None})
        if best:
            solutions.append(best)
    if reference_ranking is None:
        ranked=rank_references(case,templates,planner)
    else:
        if not isinstance(reference_ranking,list):
            raise ValueError('Saved reference ranking must be a list')
        lookup={t['id']:t for t in templates}
        ranked=[]
        ranking_ids=set()
        expected = {tid for row in inventory if row["allowed"] for tid in row["compatible_template_ids"]}
        for entry in reference_ranking:
            if not isinstance(entry,dict) or not isinstance(entry.get('template_id'),str):
                raise ValueError('Saved ranking entries require a string template_id')
            tid,score=entry['template_id'],entry.get('score')
            if tid in ranking_ids:
                raise ValueError(f'Duplicate saved ranking template_id: {tid}')
            if tid not in lookup:
                raise ValueError(f'Unknown saved ranking template_id: {tid}')
            if isinstance(score,bool) or not isinstance(score,(int,float)) or not math.isfinite(score):
                raise ValueError(f'Non-finite or nonnumeric saved ranking score: {tid}')
            if lookup[tid]['organization'] not in allowed:
                raise ValueError(f'Saved reference ranking violates requested organization policy: {tid}')
            if tid not in expected:
                raise ValueError(f'Saved reference ranking contains an incompatible template: {tid}')
            ranking_ids.add(tid)
            ranked.append((score,tid,lookup[tid]))
        if 'selection_mode' in case.get('layout_request', {}) and ranking_ids != expected:
            raise ValueError('Saved reference ranking is incomplete for all compatible allowed templates')
    # Preliminary ordering schedules work only. A first feasible result never stops reference search.
    for score,tid,t in ranked:
        evaluate(t,'reference',score)
        tested.add(tid)
    comparison = _category_comparison(case, inventory, trace, solutions, [tid for _,tid,_ in ranked])
    search={'ranked_reference_count':len(ranked),'evaluated_reference_count':len(tested),
            'evaluated_grammar_count':0,
            'optimality':('best verified candidate across every compatible reference in the allowed categories, within declared assignment/profile/scale options; no global or human-quality optimality claim' if comparison['search_complete'] else 'best verified candidate in the evaluated options only; reference search was skipped or incomplete; no exhaustive category comparison claim'),
            'reference_only':True,
            'reference_search_complete':comparison['search_complete'],
            'reference_search_policy':'all_compatible_templates',
            'early_feasible_batch_stop':False}
    if solutions:
        score,layout,plans,verification=min(solutions,key=lambda x:x[0])
        layout['search']=search
        layout['category_comparison_sha256']=canonical_hash(comparison)
        layout['layout_sha256']=canonical_hash(layout)
        return {'layout':layout,'plans':plans,'verification':verification,'trace':trace,
                'category_comparison':comparison}
    return {'layout':{'case_id':case['case_id'],'status':'NO_SOLUTION_FOUND_WITHIN_SUPPORTED_SEARCH',
                      'branch':None,'content_sha256':canonical_hash(case),'config':CONFIG,
                            'presentation_policy':dict(PRESENTATION_POLICY),
                      'selection_policy':policy,'search':search,
                      'category_comparison_sha256':canonical_hash(comparison)},
            'verification':{'passed':False,'errors':['No verified candidate; required content was not omitted']},
            'trace':trace,'plans':{},'category_comparison':comparison}


def verify_layout(case,layout,plans):
    errors=[]
    if (layout.get('presentation_policy') != PRESENTATION_POLICY
            or layout.get('config',{}).get('presentation_policy') != PRESENTATION_POLICY):
        errors.append('presentation_policy_mismatch')
    required_category=requested_organization(case)
    allowed=set(allowed_reference_organizations(case))
    if layout.get('branch')=='reference' and layout.get('reference_organization') not in allowed:
        errors.append('reference_organization_mismatch')
    if layout.get('branch')=='reference' and layout.get('reference_organization')=='illustration_centered_composition':
        transfer=layout.get('central_visual_transfer')
        if transfer is None:
            errors.append('missing_central_visual_transfer_contract')
        elif transfer.get('source_reference_id')!=layout.get('reference_id') or transfer.get('source_organization')!=layout.get('reference_organization'):
            errors.append('central_visual_source_metadata_mismatch')
    errors.extend(_central_transfer_errors(case,layout.get('central_visual_transfer'),layout['boxes']))
    boxes=layout['boxes']
    expected={'title'}|{i['id'] for i in case['content']}
    if set(boxes)!=expected:
        errors.append('missing_or_extra_item')
    if set(plans)!=expected:
        errors.append('missing_or_extra_measurement')
    m=case['canvas'].get('margin',48)
    W,H=case['canvas']['width'],case['canvas']['height']
    title_plan=plans.get('title',{})
    title_height=title_plan.get('height',0)
    if boxes.get('title') != [m,m,W-2*m,title_height]:
        errors.append('title_geometry_mismatch')
    visible_title=''.join(run['text'] for run in title_plan.get('runs',[]))
    if ''.join(visible_title.split()) != ''.join(case['title'].split()):
        errors.append('title_only_header_mismatch')
    body_y=m+title_height+case['canvas'].get('gap',24)
    for key,(x,y,w,h) in boxes.items():
        if x<m-.01 or y<m-.01 or x+w>W-m+.01 or y+h>H-m+.01:
            errors.append('page_containment')
        if key != 'title' and y<body_y-.01:
            errors.append('body_region_containment')
        if key not in plans:
            continue
        if plans[key]['width']>w+.01 or plans[key]['height']>h+.01:
            errors.append('content_overflow')
        errors.extend(validate_item(plans[key]))
    for a,b in itertools.combinations(boxes,2):
        if overlaps(boxes[a],boxes[b]):
            errors.append('foreground_overlap')
    order={k:i for i,k in enumerate(layout['reading_sequence'])}
    for a,b in case.get('relationships',{}).get('reading_order',[]):
        if order[a]>=order[b]:
            errors.append('reading_order')
    for item in case['content']:
        if item['kind']=='chart':
            marks=sorted(plans[item['id']]['chart_marks'],key=lambda m:m['row'])
            rows=item['table']['rows']
            if len(marks)!=len(rows) or any(mark['row']!=j or mark['value']!=row[item['encoding']['y']] or mark['x']!=row[item['encoding']['x']] for j,(mark,row) in enumerate(zip(marks,rows))):
                errors.append('chart_data_or_mark_count')
    transfer=layout.get('central_visual_transfer')
    central_errors=_central_transfer_errors(case,transfer,boxes)
    return {'passed':not errors,'errors':sorted(set(errors)),
            'reference_category':{'requested':required_category,'selected':layout.get('reference_organization'),
                                  'selection_mode':layout_policy(case)['selection_mode'],
                                  'allowed_reference_organizations':layout_policy(case)['allowed_reference_organizations'],
                                  'satisfied':layout.get('branch')=='reference' and layout.get('reference_organization') in allowed},
            'central_anchor_fidelity':{'enforced':transfer is not None,'passed':not central_errors if transfer else None,
                                       'central_content_id':transfer.get('central_content_id') if transfer else None,
                                       'checked_relation_count':len(transfer['relations']) if transfer else 0,
                                       'errors':central_errors,'source_artwork_reused':False,
                                       'generated_category_certified':False},
            'presentation_policy':dict(PRESENTATION_POLICY),
            'checked':['title_only_header','metadata_only_scope_and_sources','body_region_containment','reference_organization_constraint','central_visual_chart_binding_and_source_side_relations','item_completeness','page_containment','exact_glyph_bounds','text_collisions','foreground_nonoverlap','reading_traversal','chart_row_mark_binding'],
            'limitations':['Mechanical checks are not human readability validation','English/Latin shaping only; chart types bar, line, scatter, donut only']}
