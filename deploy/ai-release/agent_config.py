"""Pure, offline contract for a reversible coach Agent configuration change."""
import copy
import re

from contracts import require

AGENT_ENV = {
    'COACH_AGENT_ENABLED': 'true',
    'COACH_AGENT_TIMEOUT_SECONDS': '30',
    'COACH_BACKEND_TURN_SECONDS': '60',
}
HAIKU = 'claude-haiku-5-5'
MEMORY_BYTES = 5 * 1024**3


def candidate(original, *, image, model_id):
    """Return an exact Compose proposal; never write or run it."""
    require(model_id == HAIKU, 'AGENT_MODEL_NOT_APPROVED')
    require(isinstance(original, dict) and isinstance(original.get('services'), dict)
            and 'coach' in original['services'], 'AGENT_COACH_REQUIRED')
    coach = original['services']['coach']
    require(coach.get('image') == image and isinstance(image, str)
            and re.fullmatch(r'[^\s]+@sha256:[0-9a-f]{64}', image), 'AGENT_IMAGE_DRIFT')
    require(coach.get('read_only') is True and coach.get('cap_drop') == ['ALL']
            and coach.get('security_opt') == ['no-new-privileges:true'], 'AGENT_RUNTIME_GUARD')
    require(int(coach.get('mem_limit', 0)) == MEMORY_BYTES
            and int(coach.get('memswap_limit', 0)) == MEMORY_BYTES, 'AGENT_MEMORY_DRIFT')
    rows = coach.get('volumes', [])
    require(isinstance(rows, list) and all(isinstance(row, dict) for row in rows),
            'AGENT_MOUNTS_REQUIRED')
    volumes = {row.get('target'): row for row in rows}
    require(len(volumes) == len(rows), 'AGENT_DUPLICATE_MOUNT')
    require(all(volumes.get(name, {}).get('read_only') is True
                for name in ('/models', '/state/index')), 'AGENT_ASSET_READONLY_REQUIRED')
    env = coach.get('environment')
    require(isinstance(env, dict) and env.get('COACH_LLM_ENABLED') == 'true',
            'AGENT_LLM_REQUIRED')
    require(env.get('COACH_AGENT_ENABLED') in (None, 'false'), 'AGENT_ALREADY_ENABLED')
    for key, expected in AGENT_ENV.items():
        require(env.get(key) in (None, expected) if key != 'COACH_AGENT_ENABLED'
                else env.get(key) in (None, 'false'), 'AGENT_SETTING_DRIFT')
    result = copy.deepcopy(original)
    result['services']['coach']['environment'].update(AGENT_ENV)
    return result


def verify_pair(original, proposed, *, image, model_id):
    """Reject any peer, secret, mount, image, or resource change in the proposal."""
    require(proposed == candidate(original, image=image, model_id=model_id),
            'AGENT_UNRELATED_CHANGE')
    return copy.deepcopy(original)
