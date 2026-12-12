(() => {
'use strict';
const $ = id => document.getElementById(id);
let selectedCamera, refresh;
document.body.insertAdjacentHTML('beforeend', `
<dialog id="purge-options" aria-labelledby="purge-camera">
  <h2 id="purge-camera"></h2>
  <label>削除範囲
    <select id="purge-scope">
      <option value="test">テスト指定のみ（全期間）</option>
      <option value="period">期間指定（通常記録を含む）</option>
      <option value="all">全期間（通常記録・日時不明を含む）</option>
    </select>
  </label>
  <div id="purge-dates" hidden>
    <label>開始日（日本時間）<input type="date" id="purge-start"></label>
    <label>終了日（当日を含む）<input type="date" id="purge-end"></label>
    <p>撮影日時が不明な記録は対象外です。</p>
  </div>

  <p>カメラの登録・位置・通知設定は残ります。</p>
  <button type="button" id="purge-preview">削除対象を確認</button>
  <button type="button" id="purge-cancel">キャンセル</button>
</dialog>
<dialog id="purge-dialog" aria-labelledby="purge-title">
  <h2 id="purge-title">観測記録の削除</h2>
  <p id="purge-summary" role="status"></p>
  <form id="purge-form" hidden>
    <p id="purge-extent"></p>
    <p>統計画面の分類やデータ対象の絞り込みは適用されません。削除は取り消せません。</p>
    <label>確認のためカメラIDを入力<input id="purge-id" autocomplete="off" required></label>
    <button id="purge-confirm" disabled style="background:#ad3028;color:white">対象の観測記録を削除</button>
  </form>
  <button id="purge-close">閉じる</button>
</dialog>
`);
$('purge-cancel').onclick=()=>$('purge-options').close();
window.openCameraPurge=(camera,onDeleted)=>{
 selectedCamera=camera;
 refresh=onDeleted;
 $('purge-camera').textContent=camera+' · 観測記録の削除';
 $('purge-scope').value='test';
 $('purge-dates').hidden=true;
 $('purge-start').value='';
 $('purge-end').value='';
 $('purge-options').showModal();
};
const purgeDialog=$('purge-dialog');
let purgeTarget=null;
$('purge-scope').onchange=()=>{
 $('purge-dates').hidden=$('purge-scope').value!=='period';
};

$('purge-close').onclick=()=>purgeDialog.close();
purgeDialog.onclose=()=>{purgeTarget=null};
$('purge-preview').onclick=async()=>{
 const camera=selectedCamera;
 const scope=$('purge-scope').value;
 const params=new URLSearchParams({scope});
 let range=$('purge-scope').selectedOptions[0].textContent;
 if(scope==='period'){
   const start=$('purge-start').value, end=$('purge-end').value;
   if(!start||!end||start>end){
     alert('開始日と終了日を正しい順で指定してください。');
     return;
   }
   params.set('start',start);
   params.set('end',end);
   range=start+' ～ '+end+'（日本時間・通常記録を含む）';
 }
 const target={camera,url:'/api/admin/test-events/'+encodeURIComponent(camera)+'?'+params};
 purgeTarget=target;
 $('purge-title').textContent=camera+' · '+range;
 $('purge-summary').textContent='削除対象を確認しています…';
 $('purge-form').hidden=true;
 $('purge-id').value='';
 $('purge-confirm').disabled=true;
 $('purge-options').close();
 purgeDialog.showModal();
 try{
   const response=await fetch(target.url,{cache:'no-store'});
   const data=await response.json();
   if(purgeTarget!==target)return;
   if(!response.ok)throw new Error(data.detail||'対象を確認できませんでした。');
   if(data.scope!==scope)throw new Error('削除範囲を確認できません。サーバーの更新状況を確認してください。');
   target.revision=data.revision;
   const c=data.counts;
   const localTime=value=>new Date(value).toLocaleString('ja-JP',{timeZone:'Asia/Tokyo'});
   const dates=data.first?localTime(data.first)+' ～ '+localTime(data.last)+'（日本時間）':'日時不明';
   $('purge-extent').textContent='撮影期間：'+dates+'。テスト指定のない記録 '+(c.regular||0)+'件を含みます。'
     +(c.undated?' 日時不明 '+c.undated+'件も削除します。':'')
     +(c.skipped_undated?' 日時不明 '+c.skipped_undated+'件は除外します。':'');
   $('purge-summary').textContent='観測記録 '+c.events+'件（通常集計に含む '+(c.statistics||0)+'件）・元画像 '+(c.raw||0)+'枚・処理画像 '+(c.processed||0)+'枚・動画 '+(c.videos||0)+'本・AI結果 '+(c.results||0)+'件・人手確認履歴 '+(c.reviews||0)+'イベント分';
   $('purge-form').hidden=false;
   $('purge-id').focus();
 }catch(error){
   if(purgeTarget===target)$('purge-summary').textContent=error.message;
 }
};
$('purge-id').oninput=()=>{$('purge-confirm').disabled=$('purge-id').value!==purgeTarget?.camera};
$('purge-form').onsubmit=async event=>{
 event.preventDefault();
 const target=purgeTarget;
 if(!target?.revision||target.camera!==$('purge-id').value)return;
 $('purge-form').hidden=true;
 $('purge-close').disabled=true;
 purgeDialog.oncancel=e=>e.preventDefault();
 $('purge-summary').textContent='削除中…';
 try{
   const response=await fetch(target.url,{method:'DELETE',headers:{'Content-Type':'application/json'},
     body:JSON.stringify({camera:target.camera,revision:target.revision})});
   const data=await response.json();
   if(!response.ok)throw new Error(data.detail||'削除結果を確認できませんでした。');
   $('purge-summary').textContent=data.counts.events+'件を削除しました。';
   await refresh();
 }catch(error){
   $('purge-summary').textContent=error.message;
 }finally{
   $('purge-close').disabled=false;
   purgeDialog.oncancel=null;
 }
};
})();
