/* Camera registration owns its draft until all save steps have succeeded. */
(()=>{
 'use strict';
 const $=id=>document.getElementById('camera-'+id);
 let state,editing=null,pendingRegistration=null,dirty=false,busy=false,map,marker,loading=false;
 const node=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n};
 const status=(text,error=false)=>{const n=$('registration-status');n.textContent=text;n.setAttribute('role',error?'alert':'status');};
 async function api(url,method='GET',value){
  const response=await fetch(url,{method,headers:{'Content-Type':'application/json'},...(value===undefined?{}:{body:JSON.stringify(value)})});
  let data;
  try{data=await response.json()}catch{throw Error(url+'：応答を読み取れません（HTTP '+response.status+'）')}
  if(!response.ok||data.status==='error')throw Error(typeof data.detail==='string'?data.detail:data.message||'保存・読み込みに失敗しました');
  return data;
 }
 function setBusy(value){busy=value;const unavailable=!state?.ready;$('fields').disabled=value||unavailable;$('new').disabled=value||unavailable;$('reload').disabled=value;$('bulk').disabled=value||unavailable;
  for(const b of document.querySelectorAll('#camera-discovered button,#camera-registered button'))b.disabled=value||unavailable;}
 async function load(){
  if(loading||busy)return;loading=true;
  try{
   const requests=[['カメラ登録','/api/config/mapping'],['通知先設定','/api/config/camera_alert'],['通知先リスト','/api/config/mailing_lists'],['未登録カメラ','/api/config/unmapped_cameras'],['位置・観測情報','/api/camera-map'],['既存カメラ','/api/config/available_cameras']];
   const results=await Promise.allSettled(requests.map(([,url])=>api(url)));
   const failed=results.flatMap((r,i)=>r.status==='rejected'?[requests[i][0]+'：'+r.reason.message]:[]);
   const value=(i,fallback)=>results[i].status==='fulfilled'?results[i].value:fallback;
   const mapping=value(0,state?.mapping||{}),alerts=value(1,state?.alerts||{}),lists=value(2,state?.lists||{});
   const locations=value(4,{cameras:state?.locations||[]}).cameras||[];
   const known=value(5,{camera_ids:[]}).camera_ids||[];
   const registered=new Set([...Object.keys(mapping),...Object.values(mapping)]);
   const unmapped=[...new Set([...(value(3,{unmapped:[]}).unmapped||[]),...known,...locations.map(c=>c.camera_id)])].filter(id=>id!=='unknown'&&!registered.has(id)).sort();
   state={mapping,alerts,lists,unmapped,locations,ready:results.slice(0,5).every(r=>r.status==='fulfilled')};
   render();
   // The camera list must not depend on the user-permission editor.
   try{currentMapping=mapping;currentCameraAlert=alerts;refreshAvailableCameraIdsFromState();renderNewUserCameraOptions()}catch(e){console.warn('閲覧権限の選択肢を更新できませんでした',e)}
   if(failed.length)status('一部の情報を取得できませんでした。'+(!state.ready?'設定の上書きを防ぐため編集を停止しています。':'')+'「一覧を更新」で再試行してください。 '+failed.join(' / '),true);
   else if(!dirty)status('カメラを選択して登録・編集できます。');
  }catch(e){status('一覧を取得できませんでした。「一覧を更新」で再試行してください。 '+e.message,true)}
  finally{loading=false;setBusy(false)}
 }
 function info(id){return state.locations.find(c=>c.camera_id===id)||{}}
 function card(source,id,registered){
  const c=info(id||source),box=node('article');box.className='panel';box.style.minWidth='0';box.style.overflowWrap='anywhere';
  if(!registered&&/^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(source)){const label=node('label',' 一括登録の対象');const checkbox=node('input');checkbox.type='checkbox';checkbox.value=source;checkbox.className='camera-bulk-choice';label.prepend(checkbox);box.append(label)}
  box.append(node('h3',c.display_name||id||source),node('p','送信元ID: '+source));
  if(registered)box.append(node('p','管理用ID: '+id+' · '+(c.latitude==null?'位置未設定':'位置登録済み')));
  if(registered)box.append(node('p','通知先: '+(state.alerts[id]==='__NONE__'?'通知しない':state.alerts[id]||'既定の通知先')));
  const latest=c.latest;
  box.append(node('p',latest?.time?'最終観測: '+new Date(latest.time).toLocaleString('ja-JP',{timeZone:'Asia/Tokyo'})+'（日本時間）':'観測日時の記録なし'));
  if(latest?.images?.[0]){const img=node('img');img.src=latest.images[0];img.alt='最新観測の画像';img.loading='lazy';img.style.cssText='width:100%;height:130px;object-fit:cover;border-radius:8px';box.append(img)}
  const actions=node('div');actions.className='setup-actions';const edit=node('button',registered?'設定を編集':'このカメラを登録');edit.type='button';edit.onclick=()=>open(source,id);actions.append(edit);
  if(registered){const remove=node('button','登録解除');remove.type='button';remove.onclick=()=>unregister(source,id);actions.append(remove)}
  const camera=id||source;
  if(/^[A-Za-z0-9_-]+$/.test(camera)){
   const purge=node('button','観測記録を削除');
   purge.type='button';
   purge.onclick=()=>{
    if(busy||loading)return;
    if(dirty){status('編集中の設定を保存またはキャンセルしてください。',true);return}
    window.openCameraPurge(camera,load);
   };
   actions.append(purge);
   if(!registered){
    const remove=node('button','カメラを完全削除');
    remove.type='button';
    remove.onclick=()=>removeCamera(camera);
    actions.append(remove);
   }
  }
  if(/^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(camera)){
   const classify=node('button','過去画像を分類');classify.type='button';
   classify.onclick=()=>{if(busy||!discard())return;window.dispatchEvent(new CustomEvent('species-backfill-camera',{detail:{camera,name:c.display_name||camera}}))};actions.append(classify);
  }
  box.append(actions);return box;
 }
 function render(){
  $('discovered').replaceChildren(...state.unmapped.map(source=>card(source,null,false)));
  if(!state.unmapped.length)$('discovered').append(node('p','未登録のカメラはありません。受信前に登録する場合は「カメラを追加」を使ってください。'));
  $('registered').replaceChildren(...Object.entries(state.mapping).map(([source,id])=>card(source,id,true)));
  if(!Object.keys(state.mapping).length)$('registered').append(node('p','登録済みのカメラはありません。'));
 }
 function discard(){return !dirty||confirm('未保存の入力を破棄しますか？')}
 function suggestion(){let i=1;const used=new Set([...Object.values(state.mapping),...state.locations.map(c=>c.camera_id)]);while(used.has('CAM_'+String(i).padStart(3,'0')))i++;return 'CAM_'+String(i).padStart(3,'0')}
 function open(source='',id=null){
  if(busy||!state?.ready||!discard())return;editing=id?{source,id}:null;pendingRegistration=null;dirty=false;
  const c=id?info(id):{};$('form').hidden=false;$('form-title').textContent=id?'カメラ設定を編集':'カメラを登録';
  $('source').value=source;$('source').readOnly=!!id;$('id').value=id||(/^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(source)?source:suggestion());$('id').readOnly=!!id;
  $('color').value=c.marker_color||'#17664d';$('name').value=c.display_name||'';$('lat').value=c.latitude??'';$('lon').value=c.longitude??'';$('note').value=c.note||'';
  const options=[['','既定の通知先'],['__NONE__','通知しない'],...Object.keys(state.lists).map(n=>[n,n])];
  const selected=state.alerts[id]||'';if(!options.some(([key])=>key===selected))options.push([selected,selected+'（リスト未登録）']);
  $('alert').replaceChildren(...options.map(([value,label])=>{const opt=node('option',label);opt.value=value;return opt}));$('alert').value=selected;
  $('save').textContent=id?'変更を保存':'登録';initMap();position(true);$('form').scrollIntoView({behavior:'smooth',block:'start'});$('name').focus();
 }
 function initMap(){
  if(!window.L){$('map-hint').textContent='地図を読み込めませんでした。座標は直接入力できます。';return}
  if(!map){map=L.map('camera-register-map').setView([36.2,138.2],5);
   L.tileLayer('https://cyberjapandata.gsi.go.jp/xyz/std/{z}/{x}/{y}.png',{maxZoom:18,attribution:'<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank" rel="noopener">地理院タイル</a>'}).on('tileerror',()=>{$('map-hint').textContent='地図画像を取得できません。座標の直接入力は利用できます。'}).addTo(map);
   map.on('click',e=>{if(busy)return;$('lat').value=e.latlng.lat.toFixed(6);$('lon').value=e.latlng.lng.toFixed(6);dirty=true;position()});
  }setTimeout(()=>map.invalidateSize(),0);
 }
 function coordinates(){const a=$('lat').value,b=$('lon').value;if((a==='')!==(b===''))throw Error('緯度・経度を両方入力してください');
  if(a==='')return {latitude:null,longitude:null};const latitude=Number(a),longitude=Number(b);
  if(!Number.isFinite(latitude)||!Number.isFinite(longitude)||Math.abs(latitude)>90||Math.abs(longitude)>180)throw Error('緯度・経度の範囲を確認してください');return {latitude,longitude};}
 function position(move=false){if(marker){marker.remove();marker=null}try{const c=coordinates();if(map&&c.latitude!==null){marker=L.circleMarker([c.latitude,c.longitude],{radius:9,color:'#fff',weight:2,fillColor:$('color').value,fillOpacity:1}).addTo(map);if(move)map.setView([c.latitude,c.longitude],16)}}catch{}}
 $('form').addEventListener('input',()=>{dirty=true});
 for(const key of ['lat','lon','color'])$(key).addEventListener('input',()=>position());
 $('clear-position').onclick=()=>{$('lat').value='';$('lon').value='';dirty=true;position()};
 $('cancel').onclick=()=>{if(discard()){$('form').hidden=true;dirty=false;editing=null}};
 $('bulk').onclick=async()=>{
  if(busy||!state?.ready||!discard())return;
  const selected=[...document.querySelectorAll('.camera-bulk-choice:checked')].map(el=>el.value);
  if(!selected.length){status('一括登録するカメラを選択してください。');return}
  try{setBusy(true);const mapping=await api('/api/config/mapping');
   for(const id of selected){if(mapping[id]===id)continue;if(Object.hasOwn(mapping,id)||Object.values(mapping).includes(id))throw Error(id+' の登録内容が変更されています。一覧を更新してください');mapping[id]=id}
   await api('/api/config/mapping','POST',mapping);dirty=false;$('form').hidden=true;editing=null;setBusy(false);await load();status(selected.length+'台を既存IDのまま登録しました。名前・位置は「設定を編集」で設定できます。');
  }catch(e){status('一括登録を完了できませんでした。選択は保持しています。 '+e.message,true)}finally{setBusy(false)}
 };
 $('new').onclick=()=>open();$('reload').onclick=load;
 $('form').onsubmit=async event=>{
  event.preventDefault();if(busy||!state)return;let mappingSaved=false;
  try{
   const source=$('source').value.trim(),id=$('id').value.trim();
   if(!/^[A-Za-z0-9][A-Za-z0-9_:-]{0,127}$/.test(source))throw Error('送信元IDは半角英数字・「_」「-」「:」で入力してください');
   if(!/^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(id))throw Error('管理用IDは半角英数字・「_」「-」で入力してください');
   const location={display_name:$('name').value.trim(),...coordinates(),marker_color:$('color').value,note:$('note').value};
   setBusy(true);status('保存中…');
   const mapping=await api('/api/config/mapping');
   if(!editing){
    const retry=pendingRegistration?.source===source&&pendingRegistration.id===id&&mapping[source]===id;
    if(!retry){
     if(Object.hasOwn(mapping,source))throw Error('この送信元は登録済みです。一覧を更新して編集してください');
     if(Object.values(mapping).includes(id)||state.locations.some(c=>c.camera_id===id&&id!==source))throw Error('その管理用IDは使用済みです。別のIDを入力してください');
     pendingRegistration={source,id};await api('/api/config/mapping','POST',{...mapping,[source]:id});
    }
    mappingSaved=true;editing={source,id};$('source').readOnly=true;$('id').readOnly=true;$('save').textContent='変更を保存';
   }else if(mapping[source]!==id)throw Error('登録内容が別の操作で変更されています。一覧を更新してください');
   await api('/api/camera-map/'+encodeURIComponent(id),'PUT',location);
   const alerts=await api('/api/config/camera_alert');if($('alert').value)alerts[id]=$('alert').value;else delete alerts[id];
   await api('/api/config/camera_alert','POST',alerts);
   dirty=false;$('form').hidden=true;editing=null;setBusy(false);await load();status('カメラ情報・設置位置・通知先を保存しました。');
  }catch(e){dirty=true;status((mappingSaved||editing?'一部の設定が保存済みの場合があります。入力は保持しています。同じ内容で再度保存できます。 ':'入力は保持しています。 ')+e.message,true)}
  finally{setBusy(false)}
 };
 async function removeCamera(camera){
  if(busy||loading||!state.ready)return;
  if(dirty){status('編集中の設定を保存またはキャンセルしてください。',true);return}
  const confirmation=window.prompt(
   '「'+camera+'」の空フォルダ・位置・通知先設定・全ユーザーの閲覧権限から、このカメラを削除します。再受信すると未登録欄に戻ります。\n確認のためカメラIDを入力してください。');
  if(confirmation===null)return;
  if(confirmation!==camera){status('カメラIDが一致しないため中止しました。',true);return}
  try{
   setBusy(true);
   await api('/api/config/camera_folder/'+encodeURIComponent(camera),'DELETE',{confirmation});
   $('form').hidden=true;
   editing=null;
   pendingRegistration=null;
   await fetchConfig();
   setBusy(false);
   await load();
   if(state.ready)status(camera+' の削除が完了しました。');
  }catch(error){status(error.message,true)}
  finally{setBusy(false)}
 }
 async function unregister(source,id){
  if(busy||!discard()||!confirm('「'+id+'」の登録を解除しますか？画像は削除しません。今後の受信は送信元IDで保存されます。'))return;
  try{setBusy(true);const mapping=await api('/api/config/mapping');if(mapping[source]!==id)throw Error('登録内容が変更されています。一覧を更新してください');delete mapping[source];await api('/api/config/mapping','POST',mapping);
   dirty=false;$('form').hidden=true;editing=null;setBusy(false);await load();status('登録を解除しました。画像・位置・通知設定は残しています。');
  }catch(e){status(e.message,true)}finally{setBusy(false)}
 }
 window.addEventListener('beforeunload',e=>{if(dirty){e.preventDefault();e.returnValue=''}});
 window.addEventListener('camera-config-changed',()=>{if(!dirty)load()});
 setBusy(false);load();
})();
