"""자체 생성한 행동 흐름 SVG를 보존하는 보고서 컴포넌트."""
import streamlit.components.v2 as components
from pipo.app.report_view import CSS as BASE_CSS
from pipo.report.visuals import CSS

_flow = components.component(
    'pipo_report_flow',
    html='<div id="flow-root"></div>',
    css=BASE_CSS+CSS,
    js='''export default function(component){
      const {parentElement,data}=component;
      // 데이터는 서버의 render_paths가 생성하며 페이지 문구는 HTML 이스케이프됨.
      parentElement.querySelector('#flow-root').innerHTML=data?.html||'';
    }''',
)


def show(html,key):
    _flow(data={'html':'<article class="pipo-report">'+html+'</article>'},key=key)
