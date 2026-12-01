"""Bind the reviewed coach source to the existing bounded GPU/STT deployment."""
import os

from fastapi import APIRouter, FastAPI
from stt_runtime import attach_stt

MODEL = 'claude-haiku-5-5'


def prepare_runtime_environment(environ):
    """Agent is opt-in; retain Haiku-only, single-attempt and bounded turn settings."""
    enabled = environ.get('COACH_AGENT_ENABLED', 'false')
    if enabled not in ('true', 'false'):
        raise ValueError('AGENT_LITERAL_FLAG_REQUIRED')
    if enabled == 'true' and (environ.get('COACH_LLM_ENABLED') != 'true'
                              or environ.get('CLAUDE_MODEL') != MODEL):
        raise ValueError('AGENT_REQUIRES_APPROVED_HAIKU')
    for name, fixed in (('COACH_AGENT_TIMEOUT_SECONDS', '30'), ('COACH_BACKEND_TURN_SECONDS', '60')):
        if name in environ and environ[name] != fixed:
            raise ValueError('REVIEWED_COACH_TIMEOUT_REQUIRED')
        environ[name] = fixed


def attach_approved_stt(api, router, service_token, environment=None):
    """Remove native STT before inclusion, then keep the existing top-level STT route."""
    environment = os.environ if environment is None else environment
    if not isinstance(router, APIRouter) or not isinstance(api, FastAPI):
        raise ValueError('STT_BIND_ON_UNINCLUDED_ROUTER')
    if api.openapi_schema is not None:
        raise ValueError('STT_BIND_BEFORE_OPENAPI')
    if router.prefix != '/backend':
        raise ValueError('UPSTREAM_BACKEND_PREFIX_CONTRACT')
    matches = [route for route in router.routes
               if getattr(route, 'path', None) == '/backend/coach/transcribe'
               and 'POST' in (getattr(route, 'methods', None) or ())]
    if (len(matches) != 1 or matches[0].endpoint.__module__ != 'app.backend_bridge'
            or matches[0].endpoint.__name__ != 'transcribe'):
        raise ValueError('UPSTREAM_STT_ROUTE_CONTRACT')
    router.routes.remove(matches[0])
    api.include_router(router)
    attach_stt(api, service_token, environment)
    final = [route for route in api.routes
             if getattr(route, 'path', None) == '/backend/coach/transcribe'
             and 'POST' in (getattr(route, 'methods', None) or ())]
    if len(final) != 1 or final[0].endpoint.__module__ != 'stt_runtime':
        raise ValueError('ONE_APPROVED_STT_ROUTE_REQUIRED')
    return api


def include_approved_backend(api, settings, store, coach, registry, transcriber):
    from app.backend_bridge import backend_router
    router = backend_router(settings, store, coach, registry, transcriber)
    return attach_approved_stt(api, router, settings.backend_token)
