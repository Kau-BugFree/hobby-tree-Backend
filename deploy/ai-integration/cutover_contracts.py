"""Pure boundaries for the reviewed item worker 6 -> 10 cutover."""
import copy

from verify_compose import verify
from contracts import runtime_contract


def require_cutover_window(now):
    """Reserve 30 minutes for the 20-minute install cap plus image recovery."""
    if (now.hour == 1 and now.minute >= 30) or 2 <= now.hour < 5:
        raise ValueError('COLLECTION_OR_APPROACHING_WINDOW')


def candidate_collection(config, previous_image, candidate_image, state_dir):
    """Change only both API/worker images and the worker quota setting."""
    services = config['services']
    if services['item-api']['image'] != previous_image or services['item-worker']['image'] != previous_image:
        raise ValueError('ITEM_PREVIOUS_IMAGE_DRIFT')
    worker_env = services['item-worker']['environment']
    if worker_env.get('ADPICK_RATE_LIMIT_PER_MINUTE') != '6':
        raise ValueError('WORKER_PREVIOUS_RATE_DRIFT')
    # The active validator demands 10. Normalize the single reviewed legacy
    # field in memory so every other old setting still receives full validation.
    normalized = copy.deepcopy(config)
    normalized['services']['item-worker']['environment']['ADPICK_RATE_LIMIT_PER_MINUTE'] = '10'
    verify(normalized, collection=True, provider_state_dir=state_dir)
    candidate = copy.deepcopy(normalized)
    for role in ('item-api', 'item-worker'):
        candidate['services'][role]['image'] = candidate_image
    verify(candidate, collection=True, provider_state_dir=state_dir)
    return candidate


def candidate_worker_runtime(current):
    """Expected runtime hash if precisely one worker env value changes."""
    values = current['Config'].get('Env')
    if not isinstance(values, list):
        raise ValueError('WORKER_ENV_REQUIRED')
    matches = [value for value in values if value.startswith('ADPICK_RATE_LIMIT_PER_MINUTE=')]
    if matches != ['ADPICK_RATE_LIMIT_PER_MINUTE=6']:
        raise ValueError('WORKER_PREVIOUS_RATE_DRIFT')
    candidate = copy.deepcopy(current)
    candidate['Config']['Env'] = [
        'ADPICK_RATE_LIMIT_PER_MINUTE=10' if value == matches[0] else value
        for value in values]
    return runtime_contract(candidate)
