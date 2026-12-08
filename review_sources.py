"""Citable sources for one frozen review; authority is not a semantic verdict.

A requirement entry is eligible human-authored/confirmed material. The judge
must still check that its quoted passage imposes the claimed requirement in
the current scope. This module never extracts rules from natural language.
"""
import hashlib
import json

from script_intake import column_name


TEXT_LABELS = {
    'publish_title': '发布标题', 'body': '正文', 'cover_text': '封面文字',
    'transcript': '实际音轨转写', 'subtitles': '字幕', 'visual_notes': '画面说明',
}


def build_review_sources(snapshot, package, selected_skills, memories, media=None, images=None, *, cases=()):
    script = snapshot.get('script') or {}
    project = snapshot.get('project') or {}
    form = snapshot.get('content_form') or {}
    current_version = (snapshot.get('version') or {}).get('id')
    project_id = script.get('project_id') or project.get('id')
    form_id = script.get('content_form_id')
    common = dict(project_id=project_id, script_id=script.get('id'),
                  content_form_id=form_id, review_version_id=current_version,
                  review_stage=(snapshot.get('review_workflow') or {}).get('stage'))
    result = []
    seen = set()

    def add(kind, text, label, source_type, source_id, source_path, **metadata):
        if not isinstance(text, str) or (kind == 'requirement' and not text.strip()):
            return
        identity = [kind, source_type, source_id, source_path, metadata.get('revision_id'),
                    metadata.get('version_id'), text]
        key = source_id if kind == 'image' else kind[0].upper() + hashlib.sha256(
            json.dumps(identity, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()[:10]
        if key in seen:
            return
        seen.add(key)
        result.append(dict(common, id=key, kind=kind, text=text, label=label,
                           source_type=source_type, source_id=source_id, source_path=source_path, **metadata))

    def material_fields(value, source_type, source_id, version_id, path, label_prefix=''):
        for field, label in TEXT_LABELS.items():
            if field in value:
                add('material', value[field], label_prefix + label,
                    source_type, source_id, path + '.' + field, version_id=version_id)
        for index, tag in enumerate(value.get('tags') or []):
            add('material', tag, label_prefix + '话题标签', source_type, source_id,
                f'{path}.tags[{index}]', version_id=version_id)
        for sheet_index, sheet in enumerate(value.get('sheets') or []):
            for row_index, row in enumerate(sheet.get('rows') or []):
                for col_index, cell in enumerate(row):
                    if not isinstance(cell, str) or not cell.strip():
                        continue
                    row_number = sheet.get('start_row', 1) + row_index
                    col_number = sheet.get('start_col', 1) + col_index
                    location = f"{sheet.get('name', '工作表')} · {column_name(col_number)}{row_number}"
                    add('material', cell, label_prefix + '表格：' + location, source_type, source_id,
                        f'{path}.sheets[{sheet_index}].rows[{row_index}][{col_index}]',
                        version_id=version_id, location=location)

    def feedback_metadata(item, status):
        data = {key: item[key] for key in ('revision_id', 'location', 'origin_version_id',
                'resolved_version_id', 'decision_id', 'resolution_note') if key in item}
        data.update(status=status, requirement_type=item.get('kind', 'change'))
        if status == 'done':
            data['applicability'] = '此前已核对落实；仅在当前稿出现回退且有证据时才提出修改，不重复要求已完成事项。'
        elif status == 'unclear':
            data['applicability'] = '当前落实情况待核实，不能仅凭历史状态判定必须修改。'
        if item.get('kind') == 'preserve':
            data['applicability'] = '人工确认的保留约束，不得反向要求删改所保留的表达。' + data.get('applicability', '')
        return data

    add('requirement', snapshot.get('instruction', ''), '用户本轮要求', 'user_instruction',
        script.get('id'), 'instruction', version_id=current_version)
    add('requirement', project.get('brief', ''), '当前项目要求', 'project_brief',
        project.get('id'), 'project.brief')
    document = snapshot.get('brief_file') or snapshot.get('brief_pdf') or {}
    for index, section in enumerate(document.get('sections', [])):
        if document.get('format', 'pdf') == 'pdf':
            page = section['page']
            add('requirement', section['text'], f"{document['name']} · 第 {page} 页",
                'project_brief_pdf', project['brief_file_id'], f'brief_pdf.page[{page}]',
                page=page, ocr=section['ocr'])
        else:
            location = section['location']
            add('requirement', section['text'], f"{document['name']} · {location}",
                'project_brief_file', project['brief_file_id'], f'brief_file.sections[{index}]', location=location)
    if form and form.get('id') == form_id and form.get('project_id') in (None, project_id):
        add('requirement', form.get('brief', ''), '当前内容形式要求', 'content_form_brief',
            form['id'], 'content_form.brief')
    for skill in selected_skills or []:
        if not skill.get('project_id') or skill['project_id'] != project_id or skill.get('enabled') is False:
            continue
        add('requirement', skill.get('content', ''), '项目专属规则：' + (skill.get('name') or '已选规则'),
            'project_skill', skill.get('id'), 'content', revision_id=skill.get('version_id'), number=skill.get('number'))

    # Resolve selected IDs against the frozen, current catalogue when supplied.
    # A missing ID there was disabled, retracted, or moved out of this scope.
    catalog = {m['id']: m for m in snapshot.get('memory_catalog', [])}
    for selected in memories or []:
        memory = catalog.get(selected.get('id')) if 'memory_catalog' in snapshot else selected
        if not memory or not memory.get('enabled', True):
            continue
        scope = memory.get('scope')
        if scope != 'personal':
            if memory.get('project_id') != project_id:
                continue
            if scope == 'content_form' and memory.get('content_form_id') != form_id:
                continue
            if scope == 'creator' and (memory.get('creator_id') != script.get('creator_id') or
                    memory.get('content_form_id') not in (None, form_id)):
                continue
            if scope not in ('project', 'content_form', 'creator'):
                continue
        if 'memory_catalog' not in snapshot and any(r.get('memory_id') == memory.get('id')
                and r.get('content') == memory.get('content') for r in snapshot.get('memory_retractions', [])):
            continue
        add('requirement', memory.get('content', ''), '当前有效的已确认经验', 'memory',
            memory.get('id'), 'content', revision_id=memory.get('version_id') or memory.get('current_version_id'),
            memory_scope=scope, creator_id=memory.get('creator_id'))

    workflow = snapshot.get('review_workflow') or {}
    opinion = workflow.get('confirmed_opinion') or {}
    if opinion and opinion.get('script_id', script.get('id')) == script.get('id') and not workflow.get('content_form_changed_since_confirmation'):
        for item in workflow.get('feedback_items') or []:
            status = item.get('status', 'open')
            if item.get('legacy') or item.get('kind') not in ('change', 'preserve') or status == 'ignored':
                continue
            add('requirement', item.get('text', ''), '已确认保留项' if item['kind'] == 'preserve' else '已确认修改意见',
                'confirmed_feedback', item.get('id'), 'text', opinion_id=opinion.get('id'),
                opinion_revision=opinion.get('revision'), source_stage=opinion.get('stage'), source_version_id=opinion.get('version_id'),
                **feedback_metadata(item, status))

    feedback = snapshot.get('feedback_round') or {}
    statuses = feedback.get('current_statuses') or {}
    for item in feedback.get('items') or []:
        status = statuses.get(item.get('id'), item.get('status', 'pending'))
        if not item.get('confirmed') or status == 'ignored':
            continue
        add('requirement', item.get('text', ''), '本轮已确认客户反馈', 'feedback_round', item.get('id'), 'text',
            round_id=feedback.get('id'), source_stage=feedback.get('phase'),
            source_version_id=feedback.get('source_version_id'), **feedback_metadata(item, status))

    material_fields(package, 'manuscript', current_version, current_version, 'note_package')
    baseline = snapshot.get('approved_script') or {}
    if baseline and baseline.get('script_id', script.get('id')) == script.get('id'):
        material_fields(baseline.get('package') or {}, 'approved_script', baseline.get('id'),
                        baseline.get('version_id'), 'approved_script.package', '客户批准基准 · ')
        if 'note' in baseline:
            add('material', baseline['note'], '客户批准记录', 'approved_script', baseline.get('id'),
                'approved_script.note', version_id=baseline.get('version_id'))
    for number, image in enumerate(images or [], 1):
        source_id = image.get('source_id')
        if not isinstance(source_id, str) or not source_id:
            continue
        add('image', '', image.get('source_label') or f'配图 {number}', 'image', source_id,
            'images', version_id=current_version)
    for index, case in enumerate(cases):
        if case.get('project_id') != project_id or not case.get('confirmed') or not case.get('enabled'):
            continue
        title = case['title']
        version = case.get('version_number')
        if version:
            title += f' · V{version}'
        for field, label in (('original', '历史原文'), ('reason', '退回原因'), ('revised', '参考改法')):
            if case.get(field):
                add('case', case[field], f'{title} · {label}', 'historical_case', case['id'],
                    f'retrieved_cases[{index}].{field}', revision_id=case.get('version_id'))
    return result
