import uuid
from datetime import datetime, timezone

SAMPLE_SKILLS = (
    ('品牌与 Brief 校验', '# 目标\n对照项目 Brief 审核脚本。\n\n# 检查\n- 核心信息是否准确、自然地出现\n- 是否遗漏必须呈现的卖点\n- 是否加入 Brief 没有支持的事实\n\n# 输出\n逐条引用原文，说明问题、理由、可直接替换的表达；无法确认的事实标为待核实。'),
    ('表达与风险初筛', '# 目标\n识别绝对化承诺、虚构体验和缺乏依据的功效表述。\n\n# 边界\n这是表达风险初筛，不是法律结论。不要编造规则、资质或产品证据。\n\n# 输出\n标注原句、风险原因和保守替代表达。没有证据的地方明确说明。'),
    ('达人语气与叙事', '# 目标\n保留达人自己的表达，让脚本自然且可拍摄。\n\n# 检查\n- 开头是否具体\n- 产品植入是否顺畅\n- 是否符合达人档案的口吻\n- 结尾是否自然，有无生硬引导\n\n# 改稿\n保持原意和段落结构，不虚构使用经历，不额外增加卖点。')
)

class ValidationError(Exception):
    pass

class Conflict(ValidationError):
    pass

class ReviewItemConflict(Conflict):
    def __init__(self, current):
        self.current = current
        super().__init__('此条意见或落实状态已更新。请对照最新意见重新选择落实情况，核对依据已保留。')

class ModelConnectionConflict(Conflict):
    def __init__(self, settings, target=None):
        self.settings = settings
        target = target or settings
        vision = '开启' if target['vision_enabled'] else '关闭'
        super().__init__(f'模型连接已变更，本次未发送。请核对当前服务商 {target["base_url"]}、模型 {target["model"] or "未设置"}、图片输入{vision}、转写模型 {target["transcription_model"] or "未设置"}。')

class EditConflict(Conflict):
    def __init__(self, current, fields):
        self.current = current
        self.fields = fields
        super().__init__('另一窗口也修改了这些字段。请核对最新值和本窗口的输入，再保存。')

class ProjectConflict(EditConflict):
    pass

def merge_edited_fields(record, values, base, conflict_type=EditConflict):
    if base is None:
        return values
    current = {key: record[key] for key in values}
    if not isinstance(base, dict) or not current.keys() <= base.keys():
        raise ValidationError('请重新打开编辑窗口并核对最新内容')
    conflicts = [key for key in values if values[key] != base[key] and current[key] not in (base[key], values[key])]
    if conflicts:
        raise conflict_type(current, conflicts)
    return {key: current[key] if value == base[key] else value for key, value in values.items()}

class ScriptCreationConflict(Conflict):
    def __init__(self, script):
        self.existing_script = {'id': script['id'], 'title': script['title']}
        super().__init__('先前的提交已经建立稿件。本次输入未写入，请先查看已保存的稿件。')

def uid():return uuid.uuid4().hex
def now():return datetime.now(timezone.utc).isoformat(timespec='milliseconds')
def required(value,label,limit=100000):
    if not isinstance(value,str) or not value.strip():raise ValidationError(f'请填写{label}')
    if len(value)>limit:raise ValidationError(f'{label}最多支持 {limit:,} 字符')
    return value.strip()
def rows(cursor):return [dict(row) for row in cursor.fetchall()]
