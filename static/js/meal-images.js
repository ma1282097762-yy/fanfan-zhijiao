import { h } from './core.js?v=__APP_VERSION__';

// A new recommendation may start one job. Restored history only reads status;
// the user can explicitly request a picture for an older card.
export function mealImage(card, {restored=false, favoriteView=false}={}) {
  const id=String(card.recommendation_id || '');
  const valid=/^[0-9a-f]{32}$/.test(id);
  const name=String(card.recipe?.name || '菜谱');
  const image=h('img',{class:'meal-image-content',alt:`${name}的 AI 生成示意图`,hidden:true});
  const text=h('span',{class:'meal-image-status',text:'暂无专属配图'});
  const retry=h('button',{type:'button',class:'meal-image-retry',text:'生成配图',hidden:true});
  const root=h('div',{class:'meal-picture meal-picture-generated'},[image,text,retry]);
  if (!valid) return root;
  const endpoint=`/api/meals/v1/images/${id}`;
  let polling=null, inFlight=false, polls=0;
  const messages={not_configured:'配图服务尚未配置',not_started:'这道菜还没有配图',pending:'米粒正在画这道菜…',busy:'画图任务较多，稍后再试',failed:'这次配图没画好',error:'暂时无法读取配图'};
  function show(state, url) {
    clearTimeout(polling);
    const ready=state==='ready' && url===endpoint+'/content';
    if (ready) {
      text.hidden=true; retry.hidden=true;
      image.onload=()=>{image.hidden=false;};
      image.onerror=()=>{image.hidden=true;text.hidden=false;text.textContent='配图暂时无法加载';};
      image.src=url;
      return;
    }
    image.hidden=true; text.hidden=false;
    text.textContent=messages[state] || messages.error;
    retry.hidden=!['not_started','busy','failed','error'].includes(state);
    retry.textContent=state==='not_started'?'生成配图':'再试一次';
    if (state==='pending' && polls++<90) polling=setTimeout(()=>check(false),2000);
  }
  async function check(start) {
    if (inFlight) return;
    inFlight=true;
    try {
      const response=await fetch(endpoint,{method:start?'POST':'GET',credentials:'same-origin',cache:'no-store',
        ...(start?{headers:{'Content-Type':'application/json'},body:'{}'}:{})});
      if (!response.ok) throw new Error('unavailable');
      const result=await response.json();
      show(result.data?.state,result.data?.url);
    } catch { show('error'); }
    finally { inFlight=false; }
  }
  retry.addEventListener('click',()=>{polls=0;retry.hidden=true;text.textContent='正在准备配图…';check(true);});
  check(!restored && !favoriteView);
  return root;
}
