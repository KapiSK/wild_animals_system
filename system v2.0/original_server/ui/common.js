/* Shared navigation and system theme. Page-specific IDs and handlers remain intact. */
(()=>{
 const body=document.body,page=body.dataset.page;
 body.classList.add('app-page');
 const theme=matchMedia('(prefers-color-scheme: dark)');
 const sync=()=>document.documentElement.setAttribute('data-theme',theme.matches?'dark':'light');
 sync();theme.addEventListener('change',sync);
 const old=body.querySelector(':scope > header');
 const header=document.createElement('header');header.className='app-header';
 const brand=document.createElement('div'),strong=document.createElement('strong'),small=document.createElement('small');
 strong.textContent='WILD ANIMALS';small.textContent=page==='test'?'野生動物観測ポータル · 送信テスト':'野生動物観測ポータル';brand.append(strong,small);header.append(brand);
 const nav=document.createElement('nav');nav.setAttribute('aria-label','メイン');
 if(!['login','login-error','test'].includes(page)){
  for(const [key,url,label] of [['dashboard','/dashboard','統計'],['gallery','/gallery','画像・動画'],['map','/map','カメラ地図'],['admin','/admin','管理設定'],['logout','/logout','ログアウト']]){
   const link=document.createElement('a');link.href=url;link.textContent=label;
   if(key===page||(page==='event'&&key==='gallery'))link.setAttribute('aria-current','page');
   if(key==='admin'){
    const monitor=document.createElement('a');monitor.href='/monitor';monitor.textContent='稼働監視';
    if(page==='monitor')monitor.setAttribute('aria-current','page');
    nav.append(monitor);
    link.id=page==='dashboard'?'admin':'admin-link';
    const previous=document.getElementById(link.id);
    link.hidden=body.dataset.admin!=='true'&&(!previous||previous.hidden);
    monitor.hidden=link.hidden;
    new MutationObserver(()=>{monitor.hidden=link.hidden}).observe(link,{attributes:true,attributeFilter:['hidden']});
   }
   if(body.classList.contains('embedded'))link.target='_top';nav.append(link);
  }
 }
 header.append(nav);if(old)old.replaceWith(header);else body.prepend(header);
 if(!['login','login-error','test'].includes(page)){const mobile=document.createElement('a');mobile.href='/mobile';mobile.textContent='スマホ表示';nav.append(mobile);}
 for(const link of body.querySelectorAll('.top-actions a,.page-actions a')){
  if(['/dashboard','/gallery','/map','/admin','/logout'].includes(link.getAttribute('href')))link.remove();
 }
 if(page==='gallery'){
  const main=document.createElement('main');main.className='app-content';
  for(const node of [...body.childNodes])if(node!==header&&node.nodeName!=='SCRIPT')main.append(node);
  body.append(main);
 }
 if(page==='map'||page==='test'){
  const main=body.querySelector('main'),intro=document.createElement('div');intro.className='app-intro';
  const title=document.createElement('h1'),description=document.createElement('p');
  title.textContent=page==='map'?'カメラの位置を、地図から。':'画像送信テスト';
  description.textContent=page==='map'?'カメラの設置位置と最新の観測を確認できます。':'画像を選んで、エッジからWebへの送信を再現します。';
  intro.append(title,description);main.prepend(intro);
 }
})();
