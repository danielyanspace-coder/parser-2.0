"use strict";
const $=id=>document.getElementById(id);
let offset=0;
function element(tag,text){const e=document.createElement(tag);e.textContent=text;return e}
async function request(path,options={}){
 const response=await fetch(path,{...options,headers:{"Authorization":"Bearer "+$("token").value,"Content-Type":"application/json"}});
 if(!response.ok)throw Error("Ошибка запроса: "+response.status);
 return response.json();
}
async function load(){
 try{
  const filter=$("filter").value;
  const rows=await request("/api/reports?limit=100&offset="+offset+(filter?"&status="+encodeURIComponent(filter):""));
  $("items").replaceChildren();
  for(const row of rows){
   const item=element("article","");
   item.append(element("h2","#"+row.id+" · "+row.domain),element("p",row.category+" · "+row.status));
   const select=element("select","");
   for(const status of ["new","reviewing","closed"]){const opt=element("option",status);opt.value=status;select.append(opt)}select.value=row.status;
   const reason=element("input","");reason.placeholder="Причина изменения";reason.maxLength=250;
   const button=element("button","Сохранить");
   button.onclick=async()=>{try{await request("/api/reports/"+row.id,{method:"PATCH",body:JSON.stringify({status:select.value,reason:reason.value})});await load()}catch(e){$("message").textContent=e.message}};
   item.append(select,reason,button);$("items").append(item);
  }
  $("message").textContent="Обращений на странице: "+rows.length;
  $("prev").disabled=offset===0;$("next").disabled=rows.length<100;
 }catch(e){$("items").replaceChildren();$("message").textContent=e.message}
}
$("load").onclick=()=>{offset=0;load()};$("filter").onchange=()=>{offset=0;load()};
$("prev").onclick=()=>{offset=Math.max(0,offset-100);load()};$("next").onclick=()=>{offset+=100;load()};
