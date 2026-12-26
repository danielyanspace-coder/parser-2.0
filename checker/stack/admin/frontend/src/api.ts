export type Role='viewer'|'admin'|'superadmin';
export type Session={name:string;role:Role;csrf:string};
export async function request<T>(path:string,method='GET',body?:unknown,csrf?:string):Promise<T>{
 const response=await fetch('/admin/api'+path,{method,credentials:'same-origin',headers:{...(body!==undefined?{'Content-Type':'application/json'}:{}),...(csrf?{'X-CSRF-Token':csrf}:{})},body:body===undefined?undefined:JSON.stringify(body)});
 if(!response.ok){let detail='Ошибка запроса ('+response.status+')';try{const d=await response.json();if(typeof d.detail==='string')detail=d.detail}catch{};throw new Error(detail)}
 return response.json() as Promise<T>;
}
