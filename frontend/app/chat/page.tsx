import { redirect } from "next/navigation";

// Keep saved links working, including the two supported product handoffs.
export default async function Page({searchParams}:{searchParams:Promise<Record<string,string|string[]|undefined>>}) {
  const params=await searchParams;
  const target=new URLSearchParams({view:"assistant"});
  for(const name of ["internalSku","sku"]) {
    const value=params[name];
    if(typeof value==="string" && /^[a-zA-Z0-9._-]{1,48}$/.test(value)) {
      target.set(name,value);
      break;
    }
  }
  redirect("/admin?"+target);
}
