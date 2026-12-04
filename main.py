from dify_plugin import DifyPluginEnv, Plugin

# 600 s matches the plugin daemon limit for one call (PLUGIN_MAX_EXECUTION_TIMEOUT). Tools stop waiting earlier
# (tools/common.py MAX_WAIT) and return the creation_id.
plugin = Plugin(DifyPluginEnv(MAX_REQUEST_TIMEOUT=600))

if __name__ == "__main__":
    plugin.run()
