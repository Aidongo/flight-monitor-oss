// Receive the Google page's own shopping response in an anonymous WKWebView.
// The website produces its usual request. No user profile or credentials are read.
import Cocoa
import WebKit

let captureScript = """
(() => {
  const endpoint = '/_/FlightsFrontendUi/data/travel.frontend.flights.FlightsFrontendService/GetShoppingResults';
  const matches = value => { try { const url=new URL(value,document.baseURI); return url.origin==='https://www.google.com' && url.pathname===endpoint; } catch { return false; } };
  const query = body => {
    try {
      const wrapped=JSON.parse(new URLSearchParams(body).get('f.req'));
      const main=JSON.parse(wrapped[1])[1];
      return {one_way:main[2],cabin:main[5],passengers:main[6],segments:main[13].map(s=>({origin:s[0][0].map(a=>a[0]),destination:s[1][0].map(a=>a[0]),date:s[6]}))};
    } catch { return null; }
  };
  const emit = (status,text,metadata) => {
    if(text.length<=2000000) window.webkit.messageHandlers.flightResponse.postMessage({status,text,query:metadata});
  };
  const originalOpen=XMLHttpRequest.prototype.open;
  const originalSend=XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open=function(method,url,...rest) {
    this.flightMonitorCapture=matches(url);
    return originalOpen.call(this,method,url,...rest);
  };
  XMLHttpRequest.prototype.send=function(body) {
    if(this.flightMonitorCapture) {
      const metadata=query(body);
      this.addEventListener('load',()=>emit(this.status,this.responseText,metadata),{once:true});
    }
    return originalSend.call(this,body);
  };
  const originalFetch=window.fetch;
  window.fetch=function(resource,options) {
    const selected=matches(typeof resource==='string' || resource instanceof URL ? resource : resource.url);
    let metadata=Promise.resolve(null);
    if(selected) {
      try { metadata=options?.body ? Promise.resolve(query(options.body)) : resource.clone().text().then(query); } catch {}
    }
    const result=originalFetch.call(this,resource,options);
    if(selected) result.then(async response=>emit(response.status,await response.clone().text(),await metadata)).catch(()=>{});
    return result;
  };
})();
"""

class FlightCapture: NSObject, WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate {
    var view: WKWebView!
    var window: NSWindow!
    var finished=false
    let started=Date()
    func begin(_ target: URL, timeout: Double) {
        let configuration=WKWebViewConfiguration()
        configuration.websiteDataStore=WKWebsiteDataStore.nonPersistent()
        configuration.userContentController.add(self,name:"flightResponse")
        configuration.userContentController.addUserScript(WKUserScript(source:captureScript,injectionTime:.atDocumentStart,forMainFrameOnly:true))
        view=WKWebView(frame:NSRect(x:0,y:0,width:1440,height:900),configuration:configuration)
        view.navigationDelegate=self
        view.uiDelegate=self
        window=NSWindow(contentRect:view.frame,styleMask:[],backing:.buffered,defer:false)
        window.isReleasedWhenClosed=false
        window.contentView=view
        view.load(URLRequest(url:target))
        DispatchQueue.main.asyncAfter(deadline:.now()+timeout) { self.end(["error":"Google 页面补价等待超时"]) }
    }
    func end(_ value: [String:Any]) {
        if finished { return }
        finished=true
        var output=value
        output["elapsed_ms"]=Int(Date().timeIntervalSince(started)*1000)
        if let data=try? JSONSerialization.data(withJSONObject:output),let text=String(data:data,encoding:.utf8) {
            print(text)
            fflush(stdout)
        }
        view.stopLoading()
        view.configuration.userContentController.removeScriptMessageHandler(forName:"flightResponse")
        window.close()
        NSApplication.shared.terminate(nil)
    }
    func userContentController(_ controller: WKUserContentController,didReceive message: WKScriptMessage) {
        if let response=message.body as? [String:Any] { end(response) }
    }
    func webView(_ webView: WKWebView,decidePolicyFor action: WKNavigationAction,decisionHandler:@escaping (WKNavigationActionPolicy)->Void) {
        if action.targetFrame?.isMainFrame==true,let url=action.request.url {
            if url.host=="consent.google.com" || url.path.hasPrefix("/sorry/") {
                decisionHandler(.cancel)
                end(["status":403,"error":"Google 返回验证或同意页面，已停止补价"])
                return
            }
            if url.scheme != "https" || url.host != "www.google.com" || !url.path.hasPrefix("/travel/flights") {
                decisionHandler(.cancel)
                end(["error":"Google 搜索页发生非预期跳转"])
                return
            }
        }
        decisionHandler(.allow)
    }
    func webView(_ webView: WKWebView,decidePolicyFor response: WKNavigationResponse,decisionHandler:@escaping (WKNavigationResponsePolicy)->Void) {
        if response.isForMainFrame,let http=response.response as? HTTPURLResponse,[403,429].contains(http.statusCode) {
            decisionHandler(.cancel)
            end(["status":http.statusCode,"error":"Google 拒绝或限制页面访问"])
            return
        }
        decisionHandler(.allow)
    }
    func webView(_ webView: WKWebView,didFailProvisionalNavigation navigation: WKNavigation!,withError error: Error) {
        end(["error":"Google 页面加载失败","code":(error as NSError).code])
    }
    func webView(_ webView: WKWebView,didFail navigation: WKNavigation!,withError error: Error) {
        end(["error":"Google 页面加载失败","code":(error as NSError).code])
    }
    func webView(_ webView: WKWebView,createWebViewWith configuration: WKWebViewConfiguration,for action: WKNavigationAction,windowFeatures: WKWindowFeatures)->WKWebView? { return nil }
}

do {
    guard CommandLine.arguments.count==2,let data=CommandLine.arguments[1].data(using:.utf8),let input=try JSONSerialization.jsonObject(with:data) as? [String:Any],let value=input["url"] as? String,let url=URL(string:value),url.scheme=="https",url.host=="www.google.com",url.path=="/travel/flights" else { throw NSError(domain:"FlightMonitor",code:1) }
    let application=NSApplication.shared
    application.setActivationPolicy(.prohibited)
    let collector=FlightCapture()
    collector.begin(url,timeout:min(40,max(5,input["timeout"] as? Double ?? 40)))
    application.run()
} catch {
    print("{\"error\":\"无效的 Google 页面补价请求\"}")
    exit(1)
}
