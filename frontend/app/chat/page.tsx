import ChatPage from "./ChatPage";
import { firstScreen } from "../lib/firstScreen";

export const dynamic = "force-dynamic";

export default async function Page() {
  return <ChatPage initial={await firstScreen("chat")}/>;
}
