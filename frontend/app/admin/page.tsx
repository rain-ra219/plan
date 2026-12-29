import "./admin.css";
import AdminConsole from "../components/AdminConsole";
import { firstScreen } from "../lib/firstScreen";

export const dynamic = "force-dynamic";

export default async function AdminPage({searchParams}:{searchParams:Promise<{view?:string}>}) {
  const products = (await searchParams).view === "products";
  return <AdminConsole initial={await firstScreen("admin",products)} />;
}
