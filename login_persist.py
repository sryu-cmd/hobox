"""로그인 유지(쿠키). Secrets 의 LOGIN_KEY 가 있을 때만 켜진다.
- 로그인할 때 '아이디|만료시각|비밀번호지문'에 서명한 확인 표시를 브라우저 쿠키로 24시간 둔다.
- 화면이 새로 열려도 쿠키가 맞으면 로그인 화면을 건너뛴다. 비밀번호를 바꾸면 이전 표시는 무효가 된다.
- 쿠키는 이 브라우저에만 있고, 서명 키(LOGIN_KEY)를 모르면 만들 수 없다."""
import base64
import hashlib
import hmac
import time

PERSIST_VERSION = '2026-12-07a'
COOKIE = 'mb_auth'
TTL = 24 * 3600


def _b64(s):
    return base64.urlsafe_b64encode(s.encode('utf-8')).decode('ascii').rstrip('=')


def _unb64(s):
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4)).decode('utf-8')


def _fp(secret_part):
    return hashlib.sha256(('fp:' + str(secret_part)).encode('utf-8')).hexdigest()[:10]


def _sig(key, body):
    return hmac.new(key.encode('utf-8'), body.encode('ascii'), hashlib.sha256).hexdigest()[:40]


def make_token(user, secret_part, key, ttl=TTL, now=None):
    body = _b64(f"{user}|{int((now or time.time()) + ttl)}|{_fp(secret_part)}")
    return body + '.' + _sig(key, body)


def read_token(token, key, now=None):
    """유효하면 (아이디, 지문) 을, 아니면 None."""
    try:
        body, sig = token.split('.', 1)
        if not hmac.compare_digest(sig, _sig(key, body)):
            return None
        user, exp, fp = _unb64(body).rsplit('|', 2)
        if int(exp) < (now or time.time()):
            return None
        return user, fp
    except Exception:
        return None


def verify(token, key, secret_lookup, now=None):
    """secret_lookup(user) -> 지금 그 사용자의 비밀번호(또는 접속 코드 지문 재료). 맞으면 아이디."""
    r = read_token(token, key, now)
    if not r:
        return None
    user, fp = r
    cur = secret_lookup(user)
    if cur is None or _fp(cur) != fp:
        return None
    return user


def cookie_js(token, max_age):
    t = token or ''
    return ("<script>(function(){var s=location.protocol==='https:'?'; Secure':'';"
            f"document.cookie='{COOKIE}={t}; path=/; max-age={int(max_age)}; SameSite=Lax'+s;}})();</script>")


def run_js(st, js_html):
    """화면에 보이지 않는 자바스크립트를 한 번 실행한다(Streamlit 버전에 따라 두 방법을 차례로 쓴다)."""
    try:
        st.html(js_html, unsafe_allow_javascript=True)
    except TypeError:
        import streamlit.components.v1 as comp
        comp.html(js_html, height=0)


REFRESH_EVERY = 1800   # 로그인 상태로 쓰고 있으면 30분마다 쿠키를 새로 심어 24시간을 다시 센다


def refresh_if_due(st, make_tok, every=None):
    """로그인된 상태에서 화면이 갱신될 때마다 불린다. 마지막으로 심은 지 every초가 지났으면 새 쿠키를 심는다.
    (처음 심은 것이 어떤 이유로 안 남았어도 다음 갱신 때 다시 심어 스스로 복구한다.)"""
    try:
        now = time.time()
        last = st.session_state.get('_cookie_ts')
        if last is not None and now - last < (every or REFRESH_EVERY):
            return
        tok = make_tok()
        if tok:
            st.session_state['_cookie_ts'] = now
            run_js(st, cookie_js(tok, TTL))
    except Exception:
        pass


_STATUS_HTML = """<div id=s style="font:12px sans-serif;color:#666"></div><script>(function(){
var m=document.cookie.match(/(?:^|; )%s=([^;]*)/),e=document.getElementById('s');
if(!m){e.textContent='로그인 유지 표시: 없음 (이 브라우저를 새로 열면 로그인 화면이 나옵니다)';return;}
try{var b=m[1].split('.')[0].replace(/-/g,'+').replace(/_/g,'/');while(b.length%%4)b+='=';
var t=decodeURIComponent(escape(atob(b))).split('|');var left=parseInt(t[t.length-2])-Date.now()/1000;
if(left<=0){e.textContent='로그인 유지 표시: 만료됨';return;}
e.textContent='로그인 유지 표시: 있음 (약 '+Math.floor(left/3600)+'시간 '+Math.floor(left%%3600/60)+'분 남음)';}
catch(x){e.textContent='로그인 유지 표시: 있음';}})();</script>"""


def status_caption(st):
    """사이드바에 '이 브라우저에 로그인 유지 표시가 실제로 있는지, 몇 시간 남았는지'를 보여 준다."""
    try:
        import streamlit.components.v1 as comp
        comp.html(_STATUS_HTML.replace('%s', COOKIE).replace('%%', '%'), height=22)
    except Exception:
        pass


def why_not(st, key, lookup, now=None, browser_tok=None):
    """로그인 화면이 떴을 때 '왜 자동 로그인이 안 됐는지'를 한 줄로 알려 준다(쿠키 값은 보여 주지 않는다).
    lookup(user) -> 지금 그 사용자의 비밀번호/접속코드 재료(없으면 None)."""
    if not key:
        return '서버 설정(LOGIN_KEY)이 없거나 16자 미만이라 로그인 유지가 꺼져 있음'
    try:
        ck = st.context.cookies
        names = sorted(ck.keys())
        tok = ck.get(COOKIE)
    except Exception as e:
        names, tok = [], None
    if not tok and browser_tok:
        tok = browser_tok          # 서버로는 안 왔지만 브라우저가 직접 알려 준 표시
    if not tok:
        return (f'서버에 도착한 쿠키 중 {COOKIE} 없음 (도착한 쿠키 이름: {", ".join(names) or "없음"}); '
                + ('브라우저에도 표시 없음' if browser_tok == '' else '브라우저 확인 중'))
    try:
        body, sig = tok.split('.', 1)
    except Exception:
        return '로그인 유지 표시의 형식이 이상함'
    if not hmac.compare_digest(sig, _sig(key, body)):
        return '서명이 맞지 않음(LOGIN_KEY가 바뀌었거나 표시가 손상됨)'
    r = read_token(tok, key, now)
    if not r:
        return '로그인 유지 표시가 만료됨(24시간 경과)'
    user, fp = r
    cur = lookup(user)
    if cur is None:
        return f'표시는 유효하지만 계정 정보를 찾지 못함(계정 중지·삭제·저장소 읽기 실패 가능): {user}'
    if _fp(cur) != fp:
        return '표시는 유효하지만 비밀번호/접속 코드가 바뀐 것으로 판단됨'
    return '표시가 유효함 — 자동 로그인 시도가 이미 한 번 쓰였거나 계정 권한(중지·앱 권한) 때문'


# ───── 브라우저가 가진 로그인 유지 표시를 화면 쪽 자바스크립트가 직접 읽어서 알려 주는 방법 ─────
# 일부 환경(Streamlit Community Cloud 등)에서는 브라우저에 표시가 있어도 서버가 받는 요청에 쿠키가 실리지 않는다.
# 그래서 새 세션이 시작되면 화면 쪽 코드가 document.cookie 를 읽어 서버에 한 번 알려 준다.
_READER_HTML = """<!doctype html><html><body><script>
function send(t,d){window.parent.postMessage(Object.assign({isStreamlitMessage:true,type:t},d),'*');}
send('streamlit:componentReady',{apiVersion:1});
send('streamlit:setFrameHeight',{height:0});
var sent=false;
window.addEventListener('message',function(ev){
  if(ev.data&&ev.data.type==='streamlit:render'&&!sent){
    sent=true;
    var m=document.cookie.match(/(?:^|; )__COOKIE__=([^;]*)/);
    send('streamlit:setComponentValue',{value:m?m[1]:'',dataType:'json'});
  }
});
</script></body></html>"""

_COMP = None


def _reader():
    global _COMP
    if _COMP is None:
        import os, tempfile
        import streamlit.components.v1 as comp
        d = os.path.join(tempfile.gettempdir(), 'mb_cookie_reader_' + PERSIST_VERSION)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, 'index.html'), 'w', encoding='utf-8') as f:
            f.write(_READER_HTML.replace('__COOKIE__', COOKIE))
        _COMP = comp.declare_component('mb_cookie_reader', path=d)
    return _COMP


def browser_cookie(st):
    """브라우저의 로그인 유지 표시. None=아직 읽는 중, ''=없음, 그 밖=표시 값."""
    try:
        return _reader()(key='mb_cookie_reader', default=None)
    except Exception:
        return ''
