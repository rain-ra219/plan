export async function copyReply(field: HTMLTextAreaElement) {
  try {
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(field.value);
      return true;
    }
  } catch {
    // Embedded browsers can restrict the asynchronous clipboard API.
  }
  field.focus();
  field.select();
  return document.execCommand("copy");
}
