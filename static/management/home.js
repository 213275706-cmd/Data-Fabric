import {currentAccess, enterPage, readable} from '/static/shared/access.js?v=0.1.104';

const tools = [
 ['数据源管理','连接、扫描和发布逻辑表','/admin/data-sources','source'],
 ['字段库','维护字段定义和分类','/static/management/field-library.html','object'],
 ['数据权限中心','审批申请、配置数据访问范围','/static/management/permissions.html','object'],
 ['数据分级中心','复核等级、管理专项使用','/static/management/grading.html','object'],
 ['服务目录与发布','维护可供用户调用的服务','/static/management/services.html','service']
];

function entry(title, note, href) {
 const link=document.createElement('a');
 link.href=href;
 const name=document.createElement('strong');
 const description=document.createElement('span');
 name.textContent=title;
 description.textContent=note;
 link.append(name,description);
 return link;
}

if (await enterPage('overview')) {
 const host=document.querySelector('#admin-tools');
 for(const [title,note,href,resource] of tools) {
  if(readable(resource))host.append(entry(title,note,href));
 }
 if(currentAccess().principal?.can_manage_accounts)host.append(entry('账户权限','创建账户、分配等级及查看审计','/admin/accounts'));
 if(readable('demand')){
  const demands=document.querySelector('#admin-demands');
  document.querySelector('#admin-recent').hidden=false;
  demands.textContent='正在读取需求记录…';
  try{
   const response=await fetch('/api/management/items/demand',{credentials:'same-origin',cache:'no-store'});
   const data=await response.json();
   if(!response.ok)throw Error(data.error||'无法读取需求记录');
   const recent=[...data.items].sort((a,b)=>String(b.updated_at).localeCompare(String(a.updated_at))).slice(0,6);
   demands.replaceChildren(...recent.map(item=>entry(item.title||item.id,
    item.state==='confirmed'?'已确认规格':'查看需求进度','/static/management/intake.html?selected='+encodeURIComponent(item.id))));
   if(!recent.length)demands.textContent='暂无需求记录。';
  }catch(error){demands.textContent=error.message;}
 }
}
