# Plugins

A plugin is a folder here with a `plugin.json` file:

    my_plugin/
      plugin.json     {"title": "My tab", "script": "tab.js"}
      plugin.py       optional: def register(api): ...   adds server routes (api.route, api.data_dir, api.core, api.engine)
      tab.js          optional: App.addTab({id, title, render(el), onShow()})  adds a tab to the control panel

Restart the app and the plugin is picked up. See `notes/` for a working example.
