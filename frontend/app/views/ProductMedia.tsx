import { useEffect, useState } from "react";
import { api, API_BASE } from "../lib/api";

export type Product = {sku:string;name:string;category:string;spec:string;use:string;caution:string};
export function CatalogPicker({onPick}:{onPick:(p:Product)=>void}){
  const [items,setItems]=useState<Product[]>([]);
  useEffect(()=>{void api<{items:Product[]}>("/api/products?internal=true").then(v=>setItems(v.items)).catch(()=>setItems([]))},[]);
  return <label className="field"><span>从产品中心选择</span>
    <select defaultValue="" onChange={e=>{const p=items.find(i=>i.sku===e.currentTarget.value);if(p)onPick(p)}}>
      <option value="" disabled>{items.length?"选择商品，自动读取包装原图":"暂无可选商品"}</option>
      {items.map(p=><option key={p.sku} value={p.sku}>{p.name} · {p.spec}</option>)}
    </select></label>
}

export async function photoData(source:Blob){
  if(!["image/jpeg","image/png","image/webp"].includes(source.type)||source.size>24*1024*1024)throw Error("请选择 24 MB 内的 JPG、PNG 或 WebP 图片");
  const img=await createImageBitmap(source);
  const canvas=document.createElement("canvas");
  const scale=Math.min(1,1800/Math.max(img.width,img.height));
  canvas.width=Math.max(1,Math.round(img.width*scale));canvas.height=Math.max(1,Math.round(img.height*scale));
  const ctx=canvas.getContext("2d")!;
  ctx.fillStyle="white";ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.drawImage(img,0,0,canvas.width,canvas.height);img.close();
  return canvas.toDataURL("image/jpeg",0.92);
}

export async function catalogPhoto(sku:string){
  const res=await fetch(API_BASE+"/api/products/"+encodeURIComponent(sku)+"/reference",{credentials:"include",cache:"no-store"});
  if(!res.ok||res.status===204)throw Error("该商品暂无已授权原图，请在产品中心绑定或自行上传。");
  return photoData(await res.blob());
}
