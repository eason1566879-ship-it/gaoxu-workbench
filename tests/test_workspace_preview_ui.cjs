const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

test('late restore previews preserve new edits and release their staged backup', async () => {
  for (const change of ['modal', 'settings', 'navigation', 'none']) {
    const shown = [], discarded = [];
    const context = vm.createContext({
      settingsView() {}, document: {addEventListener() {}}, modalRoot: {children: []},
      settingsDirty: false, toast() {}
    });
    vm.runInContext(fs.readFileSync('static/workspace-maintenance.js', 'utf8'), context);
    context.workspacePreview = result => shown.push(result.preview_id);
    context.discardWorkspacePreview = async key => discarded.push(key);
    const control = {isConnected: true, disabled: false};
    let finish;
    const pending = context.loadWorkspacePreview(control, 'backup', () => new Promise(resolve => {finish = resolve}));
    assert.equal(control.disabled, true);
    let duplicateReads = 0;
    await context.loadWorkspacePreview({isConnected: true}, 'second', () => {duplicateReads++});
    assert.equal(duplicateReads, 0);
    if (change === 'modal') context.modalRoot.children.push({});
    if (change === 'settings') context.settingsDirty = true;
    if (change === 'navigation') control.isConnected = false;
    finish({preview_id: 'preview-1'});
    await pending;
    assert.deepEqual(shown, change === 'none' ? ['preview-1'] : []);
    assert.deepEqual(discarded, change === 'none' ? [] : ['preview-1']);
    assert.equal(control.disabled, false);
  }
});
