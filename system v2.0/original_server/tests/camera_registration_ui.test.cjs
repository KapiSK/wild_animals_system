// Dependency-free regression checks for partial API failures during list loading.
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../ui/camera_registration.js'), 'utf8');

class Element {
  constructor(text='') { this.textContent=text; this.children=[]; this.style={}; this.value=''; }
  prepend(...items) { this.children.unshift(...items); }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children=items; }
  addEventListener() {}
  setAttribute() {}
  get text() { return this.textContent + this.children.map(c=>c.text).join(' '); }
}

async function load(failMap=false, failPermissionEditor=false) {
  const nodes = new Map();
  const get=id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id)};
  const endpoints={
    '/api/config/mapping': {edge01:'CAM_001'},
    '/api/config/camera_alert': {}, '/api/config/mailing_lists': {},
    '/api/config/unmapped_cameras': {unmapped:[]},
    '/api/config/available_cameras': {camera_ids:['CAM_001','historical_camera']},
    '/api/camera-map': {cameras:[{camera_id:'CAM_001',display_name:'North',latitude:null}]}
  };
  get.selected=[];
  get.saved=[];
  get.events=[];
  const context={console:{warn(){}},confirm:()=>true,currentMapping:{},currentCameraAlert:{},
    refreshAvailableCameraIdsFromState(){if(failPermissionEditor)throw Error('permissions unavailable')},
    renderNewUserCameraOptions(){},
    document:{getElementById:get,createElement:()=>new Element(),querySelectorAll:selector=>selector==='.camera-bulk-choice:checked'?get.selected:[]},
    CustomEvent:class {constructor(type,options){this.type=type;this.detail=options.detail}},
    fetchConfig:async()=>{},
    window:{prompt:()=>get.answer,addEventListener(){},dispatchEvent(event){get.events.push(event)},
      openCameraPurge(camera,refresh){get.purge={camera,refresh}}},
    fetch:async (url,options={})=>{
      if(options.method==='DELETE'){
        get.saved.push({url,...JSON.parse(options.body)});
        endpoints['/api/config/available_cameras'].camera_ids=['CAM_001'];
        return {ok:true,json:async()=>({status:'ok'})};
      }
      if(failMap&&url==='/api/camera-map')throw Error('map unavailable');
      if(options.method==='POST'){get.saved.push(JSON.parse(options.body));endpoints[url]=JSON.parse(options.body);return {ok:true,json:async()=>({status:'ok'})}}
      return {ok:true,json:async()=>endpoints[url]};
    }};
  vm.runInNewContext(source,context);
  await new Promise(resolve=>setImmediate(resolve));
  return get;
}

test('map failure still displays registered and historical cameras, disables unsafe edits',async()=>{
  const get=await load(true);
  assert.match(get('camera-registered').text,/CAM_001/);
  assert.match(get('camera-discovered').text,/historical_camera/);
  assert.match(get('camera-registration-status').text,/位置・観測情報/);
  assert.equal(get('camera-new').disabled,true);
});
test('permission editor failure does not suppress camera rendering',async()=>{
  const get=await load(false,true);
  assert.match(get('camera-registered').text,/North/);
  assert.equal(get('camera-new').disabled,false);
});
test('mapped camera is not duplicated among unregistered cameras',async()=>{
  const get=await load();
  assert.doesNotMatch(get('camera-discovered').text,/CAM_001/);
  assert.match(get('camera-discovered').text,/historical_camera/);
});
test('historical classification shortcut uses storage camera ID',async()=>{
  const get=await load();
  const card=get('camera-registered').children[0];
  const actions=card.children[card.children.length-1];
  actions.children.find(c=>c.text==='過去画像を分類').onclick();
  assert.equal(get.events[0].type,'species-backfill-camera');
  assert.equal(get.events[0].detail.camera,'CAM_001');
});
test('purge opens for the storage ID without changing registration',async()=>{
  const get=await load();
  for(const [list,id] of [['camera-registered','CAM_001'],['camera-discovered','historical_camera']]){
    const actions=get(list).children[0].children.at(-1);
    actions.children.find(c=>c.text==='観測記録を削除').onclick();
    assert.equal(get.purge.camera,id);
    await get.purge.refresh();
    assert.equal(get.saved.length,0);
  }
});
test('only unregistered cameras offer removal and require exact confirmation',async()=>{
  const get=await load();
  assert.doesNotMatch(get('camera-registered').text,/カメラを完全削除/);
  const actions=get('camera-discovered').children[0].children.at(-1);
  const remove=actions.children.find(c=>c.text==='カメラを完全削除');
  get.answer='wrong';
  await remove.onclick();
  assert.equal(get.saved.length,0);
  get.answer='historical_camera';
  await remove.onclick();
  assert.deepEqual(get.saved,[{url:'/api/config/camera_folder/historical_camera',confirmation:get.answer}]);
  assert.doesNotMatch(get('camera-discovered').text,/historical_camera/);
});
test('bulk registration preserves existing mappings and selected camera ID',async()=>{
  const get=await load();
  get.selected=[{value:'historical_camera'}];
  await get('camera-bulk').onclick();
  assert.equal(get.saved.length,1);
  assert.deepEqual(get.saved[0],{edge01:'CAM_001',historical_camera:'historical_camera'});
});
