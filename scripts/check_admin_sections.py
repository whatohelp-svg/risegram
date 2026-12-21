from playwright.sync_api import sync_playwright
from pathlib import Path
import re, sys
root=Path(__file__).resolve().parents[1]
assets=root/'admin_site'
menu=(Path(sys.argv[1])/'TMessagesProj/src/main/java/org/telegram/ui/FlyGramAdminActivity.java').read_text()
keys=re.findall(r'^            \{"[^"]+","(\w+)","[^"]+","(?:shared|owner)"\}',menu,re.M)
actions=re.findall(r'"(adm:[^"]+)"',(root/'admin.py').read_text().split('def home_actions(')[1].split('async def home_screen')[0])
nav=[{'action':a,'label':a} for a in actions]
assert set(keys)=={x.split(':')[1] for x in actions}|{'overview','command'}
with sync_playwright() as p:
 b=p.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox'])
 page=b.new_page(viewport={'width':390,'height':840},reduced_motion='reduce')
 errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
 calls=[]
 def handler(route):
  name=route.request.url.split('?')[0].split('#')[0].split('/')[-1]
  if name=='console':
   d=route.request.post_data_json
   calls.append((d['mode'],d.get('value')))
   route.fulfill(json=dict(nav=nav,stats={},days=[],revision=1,screen=dict(text='Тест',buttons=[]),owner=True))
  elif name in ('','panel.js','panel.css','nav-icons.svg'):route.fulfill(path=str(assets/(name or 'index.html')))
  else:route.fulfill(status=404)
 page.route('**/*',handler)
 for key in keys+['purgephone:go','__proto__','maintswitch']:
  calls.clear()
  page.goto('https://fly.test/admin/?test='+key+'#'+key)
  page.wait_for_function('!document.getElementById("app").hidden',timeout=3000)
  page.wait_for_timeout(80)
  if key not in keys or key in ['overview','command']: assert len(calls)==2,(key,calls,errors)
  elif key=='stats': assert calls[-1][0]=='analytics',calls
  else: assert calls[-1][1] and calls[-1][1].split(':')[1]==key,(key,calls,errors)
  assert not errors,errors
 print('Verified mobile menu entries',len(keys),'and rejected 3 non-navigation hashes')
 b.close()
