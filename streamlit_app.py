"""Streamlit Cloud entry point for the existing browser UI."""
import base64
import binascii
from pathlib import Path
import re

import streamlit as st
import app as backend

ROOT = Path(__file__).resolve().parent
st.set_page_config(page_title='화재안전점검 보고서 보조', layout='wide')


def secret_names():
    try:
        return sorted(k for k in st.secrets if re.fullmatch(r'OPENAI_API_KEY(?:_[A-Za-z0-9]+)?', k))
    except (FileNotFoundError, AttributeError):
        return []


def handle_request():
    request = st.session_state.get('inspection_ui', {}).get('request')
    if not isinstance(request, dict):
        return
    request_id = request.get('id')
    response = {'id': request_id, 'ok': False, 'payload': {}}
    try:
        key_name = st.session_state.get('key_choice', '')
        if key_name not in secret_names():
            raise ValueError('Streamlit Secrets에 OPENAI_API_KEY를 설정해 주세요.')
        key = str(st.secrets[key_name])
        model = str(st.secrets.get('OPENAI_MODEL', 'gpt-4o-mini'))
        path, body = request.get('path'), request.get('body')
        if not isinstance(body, dict):
            raise ValueError('요청을 읽을 수 없습니다.')
        if path == '/correct':
            text = body.get('text')
            if not isinstance(text, str) or not text.strip() or len(text) > 8000:
                raise ValueError('교정할 지적사항을 8,000자 이내로 입력하세요.')
            result = {'corrected': backend.correct_text(text, api_key=key, model=model)}
        elif path in ('/recognize', '/recheck'):
            mime = body.get('mime')
            if mime not in ('image/jpeg', 'image/png', 'image/webp', 'application/pdf'):
                raise ValueError('JPG, PNG, WebP 또는 PDF 파일을 선택하세요.')
            encoded = body.get('data')
            if not isinstance(encoded, str) or len(encoded) > backend.MAX_FILE * 2:
                raise ValueError('파일 크기를 확인하세요. 최대 10MB입니다.')
            try:
                data = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError):
                raise ValueError('파일 내용을 읽을 수 없습니다.') from None
            if not data or len(data) > backend.MAX_FILE:
                raise ValueError('파일이 비어 있거나 10MB를 초과합니다.')
            targets = None
            if path == '/recheck':
                targets = body.get('fields')
                if not isinstance(targets, list) or not targets or len(targets) > len(backend.RECHECK_FIELDS) or any(not isinstance(k, str) or k not in backend.RECHECK_FIELDS for k in targets) or len(set(targets)) != len(targets):
                    raise ValueError('재확인할 항목을 선택하세요.')
            result = backend.recognize(data, mime, targets, api_key=key, model=model)
        else:
            raise ValueError('지원하지 않는 요청입니다.')
        response.update(ok=True, payload=result)
    except ValueError as exc:
        response['payload'] = {'error': str(exc)}
    except Exception:
        response['payload'] = {'error': '요청을 처리하지 못했습니다. 설정을 확인하고 다시 시도하세요.'}
    st.session_state['inspection_response'] = response


def build_component():
    source = (ROOT / 'index.html').read_text(encoding='utf-8')
    css = source.split('<style>', 1)[1].split('</style>', 1)[0]
    body = source.split('<body>', 1)[1].split('<script src="/phrase_catalog.js">', 1)[0]
    main_js = source.split('<script>\n', 1)[1].split('</script>', 1)[0]
    main_js = main_js.replace("$=id=>document.getElementById(id)", "$=id=>parentElement.querySelector('#'+id)")
    review_js = (ROOT / 'review_assist.js').read_text(encoding='utf-8').replace('document.querySelectorAll(', 'parentElement.querySelectorAll(')
    catalog = (ROOT / 'phrase_catalog.js').read_text(encoding='utf-8')
    js = '''
const mounted = new WeakMap();
export default function(component) {
  const {parentElement, data, setTriggerValue} = component;
  let state = mounted.get(parentElement);
  if (state) {
    state.send = setTriggerValue;
    const response = data && data.response;
    if (response && state.pending.has(response.id)) {
      const resolve = state.pending.get(response.id); state.pending.delete(response.id);
      resolve({ok: response.ok, json: async () => response.payload});
    }
    return;
  }
  state = {pending: new Map(), send: setTriggerValue}; mounted.set(parentElement, state);
  const fetch = (path, options) => new Promise((resolve, reject) => {
    const id = crypto.randomUUID(); state.pending.set(id, resolve);
    try { state.send('request', {id, path, body: JSON.parse(options.body)}); }
    catch (error) { state.pending.delete(id); reject(error); }
  });
''' + catalog + '\n' + main_js + '\n' + review_js + '''
}
'''
    return st.components.v2.component('inspection_app', html=body, css=css, js=js)


names = secret_names()
if names:
    st.selectbox('사용할 OpenAI API 키 이름', names, key='key_choice', help='키 값은 화면에 표시되지 않습니다.')
else:
    st.info('AI 기능을 사용하려면 Streamlit Secrets에 OPENAI_API_KEY를 설정하세요. 수동 입력과 문구 검색은 사용할 수 있습니다.')

ui = build_component()
ui(key='inspection_ui', data={'response': st.session_state.get('inspection_response')},
   on_request_change=handle_request)
