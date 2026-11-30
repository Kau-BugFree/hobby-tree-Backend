import json
import unittest
from unittest.mock import patch

from runner import DockerHost


class ConfigProfiles(unittest.TestCase):
    def host(self, target, service='item-api'):
        host=object.__new__(DockerHost)
        host.target=target;host.m={'service':service}
        host.base=['docker','compose','-f','/synthetic/compose.json']
        return host

    def test_existing_policy_does_not_change_profile_selection(self):
        with patch('runner.command',return_value=b'{"services":{}}') as command:
            self.host({}).render_config()
            self.assertNotIn('--profile',command.call_args.args[0])

    def test_reviewed_item_config_and_override_keep_all_definitions(self):
        with patch('runner.command',return_value=b'{"services":{"item-worker":{},"item-sync":{}}}') as command:
            result=self.host({'configProfiles':['*']}).render_config(['/synthetic/override.json'])
            self.assertIn('item-sync',result['services'])
            argv=command.call_args.args[0]
            self.assertEqual(argv.count('--profile'),1)
            self.assertEqual(argv[argv.index('--profile')+1],'*')
            self.assertIn('/synthetic/override.json',argv)

    def test_unreviewed_profile_scope_rejected_before_command(self):
        with patch('runner.command') as command:
            for target,service in [({'configProfiles':['collection']},'item-api'),
                                    ({'configProfiles':['*']},'coach'),
                                    ({'configProfiles':'*'},'item-api')]:
                with self.subTest(target=target,service=service),self.assertRaisesRegex(ValueError,'CONFIG_PROFILE_SCOPE'):
                    self.host(target,service).render_config()
            command.assert_not_called()
