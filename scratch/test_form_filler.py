"""Offline check of form_filler against a local form (model call stubbed)."""
import sys, types
sys.path.insert(0, ".")
from playwright.sync_api import sync_playwright
from veronica.integrations import browser_service as bs
from veronica.jobs import form_filler as ff

HTML = """<form>
<label for=n>Full Name *</label><input id=n required>
<div><label>Email *</label><input type=email></div>
<label for=e>Experience (years)</label><select id=e><option value=''>Select</option><option>1-3</option><option>3-5</option><option>5+</option></select>
<fieldset><legend>Willing to relocate? *</legend>
<label><input type=radio name=r> Yes</label><label><input type=radio name=r> No</label></fieldset>
<label><input type=checkbox required> I agree to the processing of my data</label>
<label for=x>Real-time video years *</label><input id=x required>
<input type=password><button>Submit</button></form>"""

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True); page = b.new_page(); page.set_content(HTML)
    s = types.SimpleNamespace(_page=page, _snapshot=[], _ref_frames={}, submit=lambda f: f())
    s._snap = types.MethodType(bs.BrowserSession._snap, s)
    s._content_frames = types.MethodType(bs.BrowserSession._content_frames, s)
    s._find = types.MethodType(bs.BrowserSession._find, s)
    s._settle = lambda *a, **k: None
    fields = ff._group_fields(ff._stamp_and_describe(s))
    for f in fields: print(ff._describe_for_model(f))
    ff._ask_model = lambda fl, facts: {str(fl[0]["ref"]): "Chandra", str(fl[1]["ref"]): "c@x.com",
        str(fl[2]["ref"]): "3-5", str(fl[3]["ref"]): "No", str(fl[4]["ref"]): True, str(fl[5]["ref"]): None}
    print(ff.fill_form_page(s, "facts"))
    print(page.evaluate("[...document.querySelectorAll('input,select')].map(e=>e.type+':'+(e.value||e.checked))"))
    b.close()
