export async function refreshAfterChatSuccess(
  refresh: () => Promise<unknown>,
  notify: (message: string) => void
): Promise<void> {
  try {
    await refresh();
  } catch {
    notify("回答已生成，会话列表刷新失败，请稍后刷新页面查看。");
  }
}
