"""Saved provider model choices and provider-reported usage."""
import asyncio
from urllib.parse import urlsplit
from domain import ValidationError, Conflict, required


REASONING_LEVELS = ('none','minimal','low','medium','high','xhigh','max','auto')


def documented_models(base_url):
    url = urlsplit(base_url)
    if url.scheme != 'https':
        return {}
    if url.netloc == 'api.teamorouter.cn' and url.path.rstrip('/') in ('/v1','/v1/chat/completions'):
        return {'deepseek-flash-1017':dict(name='DeepSeek V4.1 Flash 1017',context_window=1_000_000,
                                          documentation='https://teamorouter.cn/zh/models/deepseek-flash-1017')}
    if url.netloc == 'api.deepseek.com' and url.path.rstrip('/') in ('','/v1','/chat/completions','/v1/chat/completions'):
        return {model:dict(context_window=1_048_576,max_output_tokens=393_216,
                           default_effort='high',supported_efforts=['none','low','high','max'],
                           documentation='https://api-docs.deepseek.com/api/list-models/')
                for model in ('deepseek-flash','deepseek-v4-pro')}
    return {}


def context_window(value):
    if isinstance(value,bool):raise ValidationError('上下文容量请填写正整数 Token 数')
    if value in (None,'',0):return None
    if type(value) is not int or not 1<=value<=100_000_000:raise ValidationError('上下文容量请填写正整数 Token 数，未知可留空')
    return value


def model_options(data):
    options={o['model']:dict(model=o['model'],vision_enabled=bool(o.get('vision_enabled',False)),context_window=o.get('context_window')) for o in data.get('model_options',[]) if isinstance(o,dict) and o.get('model')}
    if data.get('model'):
        options[data['model']]=dict(model=data['model'],vision_enabled=bool(data.get('vision_enabled',False)),context_window=data.get('context_window'))
    return list(options.values())


def model_choice(data, settings):
    if not isinstance(data,dict) or set(data)-{'provider_id','base_url','model','vision_enabled','context_window',
                                              'context_capacity','reasoning_effort'}:
        raise ValidationError('模型选择格式不正确')
    if 'provider_id' in data and data['provider_id']!=settings['id']:
        raise ValidationError('模型供应商与所选连接不匹配')
    if 'provider_id' not in data or 'base_url' in data:
        if data.get('base_url')!=settings['base_url']:raise Conflict('模型接口已更换，请重新打开模型菜单')
    model=required(data.get('model'),'模型名称',200)
    options={o['model']:o for o in model_options(settings)}
    choice=options.get(model,dict(model=model,vision_enabled=bool(settings.get('vision_enabled')),context_window=None))
    if 'vision_enabled' in data:
        if type(data['vision_enabled']) is not bool:raise ValidationError('图片输入设置无效')
        choice['vision_enabled']=data['vision_enabled']
    if 'context_window' in data:choice['context_window']=context_window(data['context_window'])
    if 'context_capacity' in data:choice['context_capacity']=context_window(data['context_capacity'])
    if 'reasoning_effort' in data:
        level=data['reasoning_effort']
        if level not in REASONING_LEVELS:raise ValidationError('思考强度请选择模型支持的档位')
        choice['reasoning_effort']=level
    return choice


def select_model(settings,data):
    with settings.lock:
        profiles=settings._providers()
        old=settings._target(profiles,data.get('provider_id'))
        choice=model_choice({k:data[k] for k in ('provider_id','base_url','model','vision_enabled','context_window') if k in data},old)
        options={o['model']:o for o in model_options(old)}
        options[choice['model']]=choice
        if len(options)>200:raise ValidationError('已保存模型过多，请在模型设置中整理')
        old['model_options']=list(options.values())
        save_only=data.get('save_only') is True
        if not save_only or choice['model']==old['model']:
            old.update(choice)
        settings._write(profiles,next(iter(profiles)) if save_only else old['id'])
        return settings.public()


def remove_model_option(settings,data):
    with settings.lock:
        settings.require_revision(data)
        profiles=settings._providers()
        profile=settings._target(profiles,required(data.get('provider_id'),'供应商'))
        name=required(data.get('model'),'模型名称',200)
        if name==profile['model']:
            raise Conflict('请先为此供应商选好另一个默认模型，再移除这一项。')
        choices=[option for option in model_options(profile) if option['model']!=name]
        profile['model_options']=choices
        settings._write(profiles,next(iter(profiles)))
        return settings.public()


def model_capabilities(model):
    extra = getattr(model, 'model_extra', None) or {}
    details = {}
    name = getattr(model, 'name', None) or extra.get('name')
    if isinstance(name, str) and name.strip():
        details['name'] = name.strip()[:120]
    for field, aliases in (
        ('context_window', ('context_window', 'context_length')),
        ('max_output_tokens', ('max_output_tokens',)),
    ):
        values = (getattr(model, name, None) or extra.get(name) for name in aliases)
        value = next((v for v in values if type(v) is int and 0 < v <= 100_000_000), None)
        if value is not None:
            details[field] = value
    effort = getattr(model, 'effort', None) or extra.get('effort')
    if isinstance(effort, dict):
        default = effort.get('default_level')
        if default in REASONING_LEVELS:
            details['default_effort'] = default
        levels=effort.get('supported_levels')
        if isinstance(levels,list):
            details['supported_efforts'] = list(dict.fromkeys(level for level in levels if level in REASONING_LEVELS))
        if effort.get('can_disable') is True and 'none' not in details.get('supported_efforts',[]):
            details.setdefault('supported_efforts',[]).insert(0,'none')
    multiplier=extra.get('cost_multiplier',extra.get('price_multiplier'))
    if type(multiplier) in (int,float) and 0<=multiplier<=10000:
        details['cost_multiplier']=multiplier
    status=extra.get('load_status')
    if status in ('idle','normal','busy','limited','unavailable'):
        details['load_status']=status
    badges=extra.get('pricing_badges')
    if isinstance(badges,list):
        details['pricing_badges']=[badge for badge in ('off_peak','limited_free','subscription_priority') if badge in badges]
    return details


def available_models(settings,request=None):
    from sdk_runtime import client_for,safe_error
    if request and request.get('create_provider') is True:
        from agent import validate_url
        settings.require_revision(request)
        config=dict(base_url=validate_url(request.get('base_url')),api_key=required(request.get('api_key'),'API Key',16000))
    else:
        config=settings.checked_runtime(request,target_provider=True) if request is not None else settings.runtime()
    async def fetch():
        async with client_for(config) as client:
            page=await client.models.list(timeout=15)
            discovered = {m.id:m for m in page.data if isinstance(m.id,str) and 0<len(m.id)<=200}
            models = sorted(discovered)[:500]
            return models, {name:values for name in models if (values := model_capabilities(discovered[name]))}
    try:
        models,metadata=asyncio.run(fetch());warning='';unsupported=False
    except Exception as error:
        unsupported=getattr(error,'status_code',None) in (404,405,501)
        models=[]
        metadata={}
        warning='此接口未提供模型列表，请直接填写模型 ID。' if unsupported else '暂时无法读取模型列表，可直接填写模型 ID。'+str(safe_error(error))
    return dict(provider_id=config.get('provider_id'),base_url=config['base_url'],models=models,metadata=metadata,
                warning=warning,unsupported=unsupported)


def usage_metadata(responses,window=None):
    """Missing provider fields stay unknown rather than SDK-normalized zero."""
    def number(v):return v if type(v) is int and v>=0 else None
    entries=[]
    for response in responses:
        raw=getattr(response,'raw_usage',None) or {}
        inp=number(raw.get('prompt_tokens',raw.get('input_tokens')))
        out=number(raw.get('completion_tokens',raw.get('output_tokens')))
        details=raw.get('prompt_tokens_details',raw.get('input_tokens_details')) or {}
        output_details=raw.get('completion_tokens_details',raw.get('output_tokens_details')) or {}
        cached=next((value for value in (number(details.get('cached_tokens')),number(raw.get('prompt_cache_hit_tokens')),
                                         number(raw.get('cache_read_input_tokens'))) if value is not None),None)
        if cached is not None and (inp is None or cached>inp):cached=None
        written=next((value for value in (number(details.get('cache_write_tokens')),number(raw.get('cache_creation_input_tokens')),
                                          number(raw.get('cache_write_input_tokens'))) if value is not None),None)
        if written is not None and (inp is None or written>inp-(cached or 0)):written=None
        uncached=number(raw.get('prompt_cache_miss_tokens'))
        if uncached is None and cached is not None:uncached=inp-cached-(written or 0)
        if uncached is not None and (inp is None or uncached>inp-(cached or 0)):uncached=None
        entries.append(dict(input_tokens=inp,output_tokens=out,cached_tokens=cached,uncached_tokens=uncached,
                            cache_write_tokens=written,reasoning_tokens=number(output_details.get('reasoning_tokens'))))
    def total(key):
        values=[e[key] for e in entries]
        return sum(values) if values and all(v is not None for v in values) else None
    inp,out,cached=total('input_tokens'),total('output_tokens'),total('cached_tokens')
    last=entries[-1]['input_tokens'] if entries else None
    return dict(input_tokens=inp,output_tokens=out,total_tokens=inp+out if inp is not None and out is not None else None,
        cached_tokens=cached,uncached_tokens=total('uncached_tokens'),cache_write_tokens=total('cache_write_tokens'),
        reasoning_tokens=total('reasoning_tokens'),cache_hit_rate=cached/inp if cached is not None and inp else None,
        context_input_tokens=last,context_window=window,context_usage_rate=last/window if last is not None and window else None,
        usage_reported=inp is not None,usage_scope='review_generation',usage_requests=entries)
