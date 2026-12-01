"""Real upstream router binding, fake providers and opt-in agent configuration."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.backend_bridge import backend_router
from app.config import Settings
from app.store import Store
from coach_integration import attach_approved_stt, prepare_runtime_environment
import stt_runtime

TOKEN = 'synthetic-only-' + 'x' * 64
HEADERS = {'x-coach-service-token': TOKEN, 'content-type': 'audio/mp4'}


class AgentEnvironment(unittest.TestCase):
    def test_default_keeps_agent_off_and_existing_hardware_provider_settings(self):
        env = {'COACH_LLM_ENABLED': 'false', 'CLAUDE_MODEL': 'claude-haiku-5-5'}
        prepare_runtime_environment(env)
        self.assertNotIn('COACH_AGENT_ENABLED', env)
        self.assertEqual(env['COACH_LLM_ENABLED'], 'false')
        self.assertEqual((env['COACH_AGENT_TIMEOUT_SECONDS'], env['COACH_BACKEND_TURN_SECONDS']), ('30', '60'))

    def test_agent_requires_explicit_haiku_and_literal_flag(self):
        for env in ({'COACH_AGENT_ENABLED': 'TRUE'}, {'COACH_AGENT_ENABLED': 'true'},
                    {'COACH_AGENT_ENABLED': 'true', 'COACH_LLM_ENABLED': 'false'},
                    {'COACH_AGENT_ENABLED': 'true', 'COACH_LLM_ENABLED': 'true', 'CLAUDE_MODEL': 'other'}):
            with self.subTest(env=env), self.assertRaises(ValueError):
                prepare_runtime_environment(env)
        env = {'COACH_AGENT_ENABLED': 'true', 'COACH_LLM_ENABLED': 'true', 'CLAUDE_MODEL': 'claude-haiku-5-5'}
        prepare_runtime_environment(env)
        self.assertEqual(env['COACH_AGENT_ENABLED'], 'true')

    def test_explicit_timeout_drift_is_rejected_not_silently_overwritten(self):
        for name in ('COACH_AGENT_TIMEOUT_SECONDS', 'COACH_BACKEND_TURN_SECONDS'):
            for value in ('0', '10', '120', 'NaN', '30.0'):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError):
                    prepare_runtime_environment({name: value})


class RouteBinding(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.native = SimpleNamespace(transcribe=AsyncMock(return_value='native must not run'))
        settings = Settings(database_path=Path(self.tmp.name) / 'synthetic.sqlite', backend_token=TOKEN)
        self.router = backend_router(settings, Store(settings.database_path), SimpleNamespace(),
                                     {'cooking': {'label': '요리'}}, self.native)
        self.api = FastAPI()

    def application(self):
        return self.api

    def test_only_native_stt_is_replaced_and_disabled_route_stays_authenticated(self):
        prior = [r for r in self.router.routes if getattr(r, 'path', None) != '/backend/coach/transcribe']
        attach_approved_stt(self.api, self.router, TOKEN, {})
        self.assertEqual([r for r in self.router.routes if getattr(r, 'path', None) != '/backend/coach/transcribe'], prior)
        with TestClient(self.application()) as client:
            self.assertEqual(client.post('/backend/coach/transcribe', content=b'audio').status_code, 401)
            self.assertEqual(client.post('/backend/coach/transcribe', headers=HEADERS, content=b'audio').status_code, 503)
        self.native.transcribe.assert_not_awaited()

    def test_enabled_route_uses_only_approved_client(self):
        approved = SimpleNamespace(transcribe=AsyncMock(return_value='합성 입력'))
        with patch.object(stt_runtime, 'make_transcriber', return_value=approved):
            attach_approved_stt(self.api, self.router, TOKEN, {'COACH_STT_ENABLED': 'true'})
        with TestClient(self.application()) as client:
            response = client.post('/backend/coach/transcribe', headers=HEADERS, content=b'synthetic-audio')
        self.assertEqual(response.json(), {'text': '합성 입력'})
        approved.transcribe.assert_awaited_once_with(b'synthetic-audio')
        self.native.transcribe.assert_not_awaited()

    def test_missing_duplicate_or_repeated_binding_fails_closed(self):
        with self.assertRaisesRegex(ValueError, 'STT_BIND_ON_UNINCLUDED_ROUTER'):
            attach_approved_stt(FastAPI(), FastAPI(), TOKEN, {})
        attach_approved_stt(self.api, self.router, TOKEN, {})
        with self.assertRaisesRegex(ValueError, 'UPSTREAM_STT_ROUTE_CONTRACT'):
            attach_approved_stt(self.api, self.router, TOKEN, {})

    def test_openapi_contains_one_approved_route_after_binding(self):
        attach_approved_stt(self.api, self.router, TOKEN, {})
        schema = self.application().openapi()
        self.assertEqual(schema['paths']['/backend/coach/transcribe']['post']['operationId'],
                         'transcribe_audio_backend_coach_transcribe_post')

    def test_duplicate_native_routes_are_rejected_before_inclusion(self):
        native = next(r for r in self.router.routes if r.path == '/backend/coach/transcribe')
        self.router.routes.append(native)
        with self.assertRaisesRegex(ValueError, 'UPSTREAM_STT_ROUTE_CONTRACT'):
            attach_approved_stt(self.api, self.router, TOKEN, {})
        self.assertEqual(len(self.router.routes), 3)

    def test_cached_schema_is_rejected_before_route_changes(self):
        self.api.openapi()
        before = list(self.router.routes)
        with self.assertRaisesRegex(ValueError, 'STT_BIND_BEFORE_OPENAPI'):
            attach_approved_stt(self.api, self.router, TOKEN, {})
        self.assertEqual(self.router.routes, before)


if __name__ == '__main__':
    unittest.main()
