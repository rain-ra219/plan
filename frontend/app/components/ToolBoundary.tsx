import { Component, type ReactNode } from "react";

/** Keep navigation usable if a lazy tool chunk or its render fails. */
export class ToolBoundary extends Component<{children:ReactNode}, {failed:boolean}> {
  state = {failed:false};

  static getDerivedStateFromError() {
    return {failed:true};
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return <div className="notice" role="alert">
      当前工具暂时无法打开。可以切换到其他菜单，或刷新页面重试。
      <button onClick={() => window.location.reload()}>刷新页面</button>
    </div>;
  }
}
