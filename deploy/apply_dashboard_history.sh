(
  set -eu
  cd '/home/slab/prod_env/wild_animals_cloud_38d97369502a/system v2.0/original_server/ui'
  python3 - <<'PY'
import hashlib, os, shutil, tempfile
from pathlib import Path

page = Path('dashboard.html')
if page.is_symlink() or not page.is_file():
    raise SystemExit('Unexpected dashboard path')
original = page.read_bytes()
source = original.decode('utf8').replace(b'\r\n'.decode(), '\n')
current = hashlib.sha256(source.encode()).hexdigest()
expected = '40bd576e37e7b8011a57745e50f7f66d41712bfba4209fcbcc2a8b379d29c99b'
if current == expected:
    print('Dashboard already updated')
    raise SystemExit(0)
if current not in ('27119021ca7ac8d516cd52947732ceffedf8501f53ed510fc6cf38fa5c325001', '6709f1482b5217724618ba957f9931ffb418880af161f96b192d9e0af38eee59'):
    raise SystemExit('Unexpected dashboard version. Update cancelled.')
lines = source.splitlines(True)
lines[56:56] = r'''async function openHistory(row){
 const dialog=$('history'), content=$('history-content');
 const url='/api/observations/'+encodeURIComponent(row.camera_id)+'/'+encodeURIComponent(row.event_id)+'/history';
 $('history-title').textContent='修正履歴 · '+row.camera_id+' / '+row.event_id;
 $('history-json').href=url;
 content.replaceChildren(element('p','履歴を読み込んでいます…'));
 const request=new AbortController();
 dialog.onclose=()=>request.abort();
 dialog.showModal();
 dialog.scrollTop=0;
 try{
   const response=await fetch(url,{signal:request.signal,cache:'no-store'});
   if(!response.ok)throw new Error();
   const data=await response.json();
   if(request.signal.aborted)return;
   const entries=[...(data.history||[])].reverse();
   const labels={auto:'AI判定に戻す',no_animal:'動物なし',unknown:'判別不能',species:'種名を確認'};
   content.replaceChildren(element('p',entries.length?'全'+entries.length+'件 · 新しい順（日本時間）':'修正履歴はありません。','subtitle'));
   entries.forEach((entry,index)=>{
     const item=element('section');
     const result=entry.review_status==='species' && entry.species?.length
       ? entry.species.join('、') : labels[entry.review_status]||entry.review_status||'判定記録なし';
     const date=new Date(entry.updated_at);
     const time=entry.updated_at && Number.isFinite(date.getTime())
       ? date.toLocaleString('ja-JP',{timeZone:'Asia/Tokyo'}) : '日時記録なし';
     item.append(element('h3',(index===0?'最新 · ':'')+result),
                 element('p',time+' / '+(entry.updated_by||'修正者の記録なし'),'subtitle'));
     if(entry.note){
       const note=element('p',entry.note);
       note.style.whiteSpace='pre-wrap';
       item.append(note);
     }
     content.append(item,element('hr'));
   });
   content.append(element('h3','初回の人手確認前のAI推論結果'));
   appendPredictions(content,{speciesnet:data.original_inference});
 }catch(error){
   if(!request.signal.aborted)content.replaceChildren(element('p','履歴を取得できませんでした。ログイン状態と管理者権限を確認してください。','error'));
 }
}
'''.splitlines(True)
lines[50:51] = r''' const actions=element('div',undefined,'actions'),link=element('a','画像・動画');
 link.href=detail;
 actions.append(link);
 if(data.viewer.role==='admin'){
   const edit=element('button',row.reviewed?'確認内容を編集':'画像を見て確認');
   edit.onclick=()=>openEditor(row);
   actions.append(edit);
   if(row.review_count){
     const audit=element('button','修正履歴を見る');
     audit.onclick=()=>openHistory(row);
     actions.append(audit);
   }
 }
 content.append(actions);card.append(content);body.append(card);
'''.splitlines(True)
lines[27:27] = r'''<dialog id="history" aria-labelledby="history-title" style="overflow-wrap:anywhere">
  <form method="dialog" style="float:right"><button autofocus>閉じる</button></form>
  <h2 id="history-title">修正履歴</h2>
  <div id="history-content" aria-live="polite"></div>
  <p><a id="history-json" target="_blank" rel="noopener">元のJSONを開く</a></p>
</dialog>
'''.splitlines(True)

updated = ''.join(lines).encode()
if hashlib.sha256(updated).hexdigest() != expected:
    raise SystemExit('Checksum mismatch. Update cancelled.')
with tempfile.TemporaryDirectory(dir=page.resolve().parent) as tmp:
    staged = Path(tmp) / page.name
    staged.write_bytes(updated)
    shutil.copymode(page, staged)
    backup = Path(tempfile.mkdtemp(prefix='dashboard-backup-',dir=Path.home())) / page.name
    shutil.copy2(page, backup)
    if page.read_bytes() != original or backup.read_bytes() != original:
        raise SystemExit('Dashboard changed during update')
    os.replace(staged, page)
    print('Dashboard updated. Backup:', backup)
PY
)
