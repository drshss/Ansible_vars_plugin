from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = '''
---
name: nbot_config_context
version_added: "1.0.0"
short_description: Load variables from Nautobot config context
description:
    - Fetches config context from Nautobot API
    - Option precedence 1) AAP Extra Vars 2) Config file
    - If required options not found playbook fails
    - API credentials from env vars NAUTOBOT_URL NAUTOBOT_TOKEN
author:
    - Adarsh (@adarsh)
'''

import os
import time
import copy
import json
import yaml
import requests
from ansible.inventory.host import Host
from ansible.inventory.group import Group
from ansible.plugins.vars import BaseVarsPlugin
from ansible.utils.vars import combine_vars
from ansible.module_utils.common.text.converters import to_native
from ansible.errors import AnsibleError

CONFIG_FILE_NAME = 'nbot_config_context.yml'


class VarsModule(BaseVarsPlugin):
    NAME = 'myorg.nautobot.nbot_config_context'
    REQUIRES_ENABLED = True

    _cache = {}
    _cache_timestamp = {}
    _group_vars_fetched = False
    _group_vars_data = {}
    _config_file_loaded = False
    _config_file_data = {}

    def __init__(self):
        super(VarsModule, self).__init__()
        self._extra_vars = {}

    def _load_config_file(self, path):
        if VarsModule._config_file_loaded:
            return VarsModule._config_file_data
        
        search_paths = []
        if path:
            base_dir = os.path.dirname(path) if os.path.isfile(path) else path
            search_paths.extend([
                os.path.join(base_dir, 'vars_plugins', CONFIG_FILE_NAME),
                os.path.join(base_dir, CONFIG_FILE_NAME),
                os.path.join(base_dir, '..', 'vars_plugins', CONFIG_FILE_NAME),
                os.path.join(base_dir, '..', CONFIG_FILE_NAME),
            ])
        
        search_paths.extend([
            os.path.join('/runner/project', 'vars_plugins', CONFIG_FILE_NAME),
            os.path.join('/runner/project', CONFIG_FILE_NAME),
            os.path.join(os.getcwd(), 'vars_plugins', CONFIG_FILE_NAME),
            os.path.join(os.getcwd(), CONFIG_FILE_NAME),
        ])
        
        for config_path in search_paths:
            config_path = os.path.normpath(config_path)
            if os.path.isfile(config_path):
                try:
                    with open(config_path, 'r', encoding='utf-8') as f:
                        data = yaml.safe_load(f)
                        if data and isinstance(data, dict):
                            VarsModule._config_file_data = data
                            VarsModule._config_file_loaded = True
                            self._display.v("[nbot_config_context] Loaded config: " + config_path)
                            return data
                except (IOError, OSError, yaml.YAMLError) as e:
                    self._display.warning("[nbot_config_context] Config error: " + to_native(e))
        
        VarsModule._config_file_loaded = True
        return {}

    def _load_extra_vars(self):
        """Load extra vars from ansible-runner extravars file (used by AAP/AWX)."""
        extra_vars = {}
        
        # ansible-runner places extravars in these locations
        runner_paths = [
            '/runner/env/extravars',
            '/runner/project/env/extravars',
            os.path.join(os.getcwd(), 'env', 'extravars'),
        ]
        
        # Also check RUNNER_PRIVATE_DATA_DIR if set
        private_data_dir = os.environ.get('RUNNER_PRIVATE_DATA_DIR', '')
        if private_data_dir:
            runner_paths.insert(0, os.path.join(private_data_dir, 'env', 'extravars'))
        
        for extravars_path in runner_paths:
            extravars_path = os.path.normpath(extravars_path)
            if os.path.isfile(extravars_path):
                try:
                    with open(extravars_path, 'r', encoding='utf-8') as f:
                        content = f.read()
                        # Try JSON first, then YAML
                        try:
                            parsed = json.loads(content)
                        except json.JSONDecodeError:
                            parsed = yaml.safe_load(content)
                        
                        if isinstance(parsed, dict):
                            extra_vars.update(parsed)
                            self._display.v("[nbot_config_context] Loaded extra vars from " + extravars_path)
                            break
                except (IOError, OSError, yaml.YAMLError) as e:
                    self._display.warning("[nbot_config_context] Failed to load extravars: " + to_native(e))
        
        return extra_vars

    def _get_option(self, key):
        defaults = {
            'api_endpoint': '',
            'token': '',
            'validate_certs': True,
            'timeout': 60,
            'nautobot_environment': '',
            'config_context_names': [],
            'flatten': True,
            'merge_strategy': 'deep',
            'stage': 'task',
            'cache_enabled': True,
            'cache_timeout': 3600,
        }

        bool_keys = ('validate_certs', 'flatten', 'cache_enabled')
        int_keys = ('timeout', 'cache_timeout')
        list_keys = ('config_context_names',)

        def convert_value(value, k):
            if k in bool_keys:
                if isinstance(value, bool):
                    return value
                return str(value).lower() in ('true', '1', 'yes')
            if k in int_keys:
                try:
                    return int(value)
                except (ValueError, TypeError):
                    return defaults.get(k)
            if k in list_keys:
                if isinstance(value, list):
                    return value
                if isinstance(value, str):
                    return [v.strip() for v in value.split(',') if v.strip()]
                return []
            return value

        # 1. Extra vars (HIGHEST priority)
        if key in self._extra_vars:
            return convert_value(self._extra_vars[key], key)

        # 2. Environment variables (for credentials)
        env_map = {'api_endpoint': 'NAUTOBOT_URL', 'token': 'NAUTOBOT_TOKEN'}
        if key in env_map:
            env_value = os.environ.get(env_map[key])
            if env_value:
                return env_value

        # 3. Config file
        if key in VarsModule._config_file_data:
            return convert_value(VarsModule._config_file_data[key], key)

        # 4. Default
        return defaults.get(key)

    def _validate_required_options(self):
        errors = []
        
        nautobot_environment = self._get_option('nautobot_environment')
        if not nautobot_environment:
            sources_checked = []
            if self._extra_vars:
                sources_checked.append("AAP Extra Vars")
            if VarsModule._config_file_data:
                sources_checked.append("Config file (" + CONFIG_FILE_NAME + ")")
            
            if sources_checked:
                errors.append("'nautobot_environment' not found in: " + ", ".join(sources_checked))
            else:
                errors.append("'nautobot_environment' not set - no extra vars or config file found")
        
        if not self._get_option('api_endpoint'):
            errors.append("NAUTOBOT_URL environment variable not set")
        
        if not self._get_option('token'):
            errors.append("NAUTOBOT_TOKEN environment variable not set")
        
        if errors:
            return False, "; ".join(errors)
        return True, None

    def _is_cache_valid(self, cache_key):
        if not self._get_option('cache_enabled'):
            return False
        if cache_key not in self._cache_timestamp:
            return False
        elapsed = time.time() - self._cache_timestamp[cache_key]
        return elapsed < self._get_option('cache_timeout')

    def _deep_merge(self, base, override):
        result = copy.deepcopy(base)
        for key, value in override.items():
            if key in result and isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = self._deep_merge(result[key], value)
            else:
                result[key] = copy.deepcopy(value)
        return result

    def _get_tag_names(self, tags):
        if not tags or not isinstance(tags, list):
            return []
        return [t['name'].lower() for t in tags if isinstance(t, dict) and 'name' in t]

    def _filter_config_contexts(self, all_contexts, environment, context_names):
        filtered = []
        env_lower = environment.lower()
        for ctx in all_contexts:
            ctx_tags = self._get_tag_names(ctx.get('tags', []))
            if env_lower not in ctx_tags:
                continue
            if context_names:
                if not any(name.lower() in ctx_tags for name in context_names):
                    continue
            filtered.append(ctx)
        return filtered

    def _fetch_config_contexts(self):
        nautobot_environment = self._get_option('nautobot_environment')
        context_names = self._get_option('config_context_names')
        merge_strategy = self._get_option('merge_strategy')

        cache_key = "config_context_" + nautobot_environment + "_" + str(tuple(sorted(context_names)))
        
        if self._is_cache_valid(cache_key):
            self._display.v("[nbot_config_context] Using cached data")
            return self._cache.get(cache_key, {})

        api_endpoint = self._get_option('api_endpoint').rstrip('/')
        if api_endpoint.endswith('/graphql'):
            api_endpoint = api_endpoint[:-8]
        if api_endpoint.endswith('/api'):
            api_endpoint = api_endpoint[:-4]

        token = self._get_option('token')
        headers = {
            'Authorization': 'Token ' + token,
            'Content-Type': 'application/json',
            'Accept': 'application/json',
        }

        merged_data = {}

        try:
            url = api_endpoint + "/api/extras/config-contexts/"
            all_contexts = []
            params = {'is_active': True, 'limit': 1000}
            
            self._display.v("[nbot_config_context] Fetching from Nautobot, env=" + nautobot_environment)
            
            while url:
                response = requests.get(
                    url,
                    headers=headers,
                    params=params,
                    timeout=self._get_option('timeout'),
                    verify=self._get_option('validate_certs')
                )
                response.raise_for_status()
                data = response.json()
                all_contexts.extend(data.get('results', []))
                url = data.get('next')
                params = {}
            
            filtered = self._filter_config_contexts(all_contexts, nautobot_environment, context_names)
            self._display.v("[nbot_config_context] Found " + str(len(filtered)) + " matching contexts")
            
            if not filtered:
                return {}
            
            sorted_contexts = sorted(filtered, key=lambda x: x.get('weight', 1000))
            
            for ctx in sorted_contexts:
                ctx_data = ctx.get('data', {})
                if ctx_data:
                    if merge_strategy == 'deep':
                        merged_data = self._deep_merge(merged_data, ctx_data)
                    else:
                        merged_data = combine_vars(merged_data, ctx_data)
            
            self._cache[cache_key] = merged_data
            self._cache_timestamp[cache_key] = time.time()

        except requests.exceptions.RequestException as e:
            self._display.error("[nbot_config_context] API error: " + to_native(e))

        return merged_data

    # =====================================================
    # TEMPORARY FUNCTION FOR TESTING - REMOVE LATER
    # =====================================================
    def _load_cli_extra_vars(self):
        """
        TEMPORARY: Load extra vars passed via CLI -e option for local testing.
        This parses sys.argv to find -e/--extra-vars arguments.
        REMOVE THIS FUNCTION BEFORE PRODUCTION USE.
        """
        import sys
        cli_extra_vars = {}
        
        args = sys.argv[1:]  # Skip the script name
        i = 0
        while i < len(args):
            arg = args[i]
            value = None
            
            # Handle -e key=value or --extra-vars key=value
            if arg in ('-e', '--extra-vars') and i + 1 < len(args):
                value = args[i + 1]
                i += 2
            # Handle -e=value or --extra-vars=value
            elif arg.startswith('-e='):
                value = arg[3:]
                i += 1
            elif arg.startswith('--extra-vars='):
                value = arg[13:]
                i += 1
            else:
                i += 1
                continue
            
            if value:
                # Check if it's a file reference (@filename)
                if value.startswith('@'):
                    filepath = value[1:]
                    if os.path.isfile(filepath):
                        try:
                            with open(filepath, 'r', encoding='utf-8') as f:
                                content = f.read()
                                try:
                                    parsed = json.loads(content)
                                except json.JSONDecodeError:
                                    parsed = yaml.safe_load(content)
                                if isinstance(parsed, dict):
                                    cli_extra_vars.update(parsed)
                                    self._display.v("[nbot_config_context] TESTING: Loaded CLI extra vars from file: " + filepath)
                        except (IOError, OSError, yaml.YAMLError) as e:
                            self._display.warning("[nbot_config_context] TESTING: Failed to load file: " + to_native(e))
                # Check if it's JSON
                elif value.startswith('{'):
                    try:
                        parsed = json.loads(value)
                        if isinstance(parsed, dict):
                            cli_extra_vars.update(parsed)
                            self._display.v("[nbot_config_context] TESTING: Loaded CLI extra vars (JSON)")
                    except json.JSONDecodeError:
                        pass
                # Otherwise treat as key=value format
                elif '=' in value:
                    key, _, val = value.partition('=')
                    if key:
                        # Try to parse value as JSON for complex types
                        try:
                            cli_extra_vars[key] = json.loads(val)
                        except (json.JSONDecodeError, TypeError):
                            cli_extra_vars[key] = val
                        self._display.v("[nbot_config_context] TESTING: Loaded CLI extra var: " + key)
        
        return cli_extra_vars
    # =====================================================
    # END TEMPORARY FUNCTION
    # =====================================================

    def get_vars(self, loader, path, entities, cache=True):
        super(VarsModule, self).get_vars(loader, path, entities)
        
        # 1. Load config file
        self._load_config_file(path)
        
        # 2. Load extra vars from AAP
        self._extra_vars = self._load_extra_vars()
        
        # 3. TEMPORARY: Load CLI extra vars for testing (merge with AAP extra vars)
        cli_vars = self._load_cli_extra_vars()
        if cli_vars:
            self._extra_vars.update(cli_vars)
        
        # Log sources
        if self._extra_vars:
            self._display.v("[nbot_config_context] Extra vars keys: " + str(list(self._extra_vars.keys())))
        if VarsModule._config_file_data:
            self._display.v("[nbot_config_context] Config file keys: " + str(list(VarsModule._config_file_data.keys())))
        
        # Check stage
        stage = self._get_option('stage')
        current_stage = 'inventory' if cache else 'task'
        
        if stage == 'inventory' and current_stage != 'inventory':
            return {}
        if stage == 'task' and current_stage != 'task':
            return {}
        
        # 3. Validate required options - FAIL if missing
        is_valid, error_msg = self._validate_required_options()
        if not is_valid:
            raise AnsibleError("[nbot_config_context] FATAL: " + error_msg)
        
        # Log where nautobot_environment came from
        if 'nautobot_environment' in self._extra_vars:
            self._display.v("[nbot_config_context] Using nautobot_environment from EXTRA VARS: " + str(self._extra_vars['nautobot_environment']))
        elif 'nautobot_environment' in VarsModule._config_file_data:
            self._display.v("[nbot_config_context] Using nautobot_environment from CONFIG FILE: " + str(VarsModule._config_file_data['nautobot_environment']))
        
        # 4. Fetch data
        data = {}
        for entity in entities:
            if isinstance(entity, (Group, Host)):
                if not VarsModule._group_vars_fetched:
                    VarsModule._group_vars_data = self._fetch_config_contexts()
                    VarsModule._group_vars_fetched = True
                
                if VarsModule._group_vars_data:
                    if self._get_option('flatten'):
                        data = VarsModule._group_vars_data
                    else:
                        data = {'config_context': VarsModule._group_vars_data}
                break

        return data
