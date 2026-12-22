# -*- coding: utf-8 -*-
"""Testes do cache, fila offline e fallback Android do NutriLab Mobile."""
import os
import re
import shutil
import sys
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import integracao_mobile as im
import mapa_db as mdb
try:
    from mobile import servidor as sv
except ImportError:
    sv = None

ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / "mobile" / "static" / "index.html"
JAVA = ROOT / "mobile" / "android" / "app" / "src" / "br" / "nutrilab" / "mobile" / "MainActivity.java"
BAT = ROOT / "scripts" / "build" / "mobile" / "Gerar_APK.bat"


class TestMobileOffline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        texto = HTML.read_text(encoding="utf-8")
        scripts = re.findall(r"<script>(.*?)</script>", texto, re.S)
        cls.offline_js = next(script for script in scripts if "/* Cache offline do APK" in script)
        cls.html = texto

    def node(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js não instalado neste ambiente.")
        return node

    def test_sintaxe_javascript(self):
        node = self.node()
        with tempfile.TemporaryDirectory() as tmp:
            js = Path(tmp) / "offline.js"
            js.write_text(self.offline_js, encoding="utf-8")
            r = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_sintaxe_de_todos_os_scripts_inline(self):
        """Nenhum script inline pode chegar ao navegador com sintaxe inválida."""
        node = self.node()
        scripts = re.findall(r"<script>(.*?)</script>", self.html, re.S)
        with tempfile.TemporaryDirectory() as tmp:
            for i, script in enumerate(scripts):
                js = Path(tmp) / f"inline_{i}.js"
                js.write_text(script, encoding="utf-8")
                r = subprocess.run([node, "--check", str(js)], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, f"Script inline {i} inválido:\n{r.stderr}")

    def test_cache_offline_fila_e_atualizacao_local_do_mapa(self):
        node = self.node()
        prelude = r"""
const assert=require('assert');
global.window=global;global.addEventListener=()=>{};
global.location={href:'http://127.0.0.1:8765/'};
const store=new Map();
global.localStorage={getItem:k=>store.has(k)?store.get(k):null,setItem:(k,v)=>store.set(k,String(v)),removeItem:k=>store.delete(k)};
global.document={addEventListener(){},documentElement:{dataset:{},style:{setProperty(){}}},body:{appendChild(){},style:{}},querySelectorAll(){return []},createElement(){return {style:{},className:'',innerHTML:'',querySelector(){return {onclick:null,textContent:''}},remove(){}}}};
let online=true;
global.fetch=async (input,init={})=>{
 if(!online)throw new TypeError('offline');
 const u=new URL(typeof input==='string'?input:input.url,location.href);
 if(u.pathname==='/api/mapa' && (!init.method||init.method==='GET'))
  return new Response(JSON.stringify({linhas:[{id_leito:1,codigo:'A01',nome:'Paciente base',idade_anos:70,cor:'B',suplementos:[]}]}),{status:200,headers:{'Content-Type':'application/json'}});
 if(u.pathname==='/api/eu')
  return new Response(JSON.stringify({usuario:{id:1,nome:'Copa'},hoje:'2026-11-22'}),{status:200,headers:{'Content-Type':'application/json'}});
 return new Response(JSON.stringify({ok:true}),{status:200,headers:{'Content-Type':'application/json'}});
};
window.NL={isStaff:()=>false,token:()=>'',userId:()=>1};
"""
        verificacao = r"""
(async()=>{
 const url='/api/mapa?setor=1&data=2026-11-22';
 let r=await fetch(url);let first=await r.json();assert.equal(first.linhas[0].nome,'Paciente base');
 online=false;
 r=await fetch(url);let cached=await r.json();assert.equal(cached.__offline,true);
 const body={setor:1,data:'2026-11-22',linhas:[{id_leito:1,nome:'Paciente alterado',cor:'N',
  suplementos:[{id_suplemento:1,nome:'Fórmula',ml_oferta:100,agua_ml:20,refeicoes:['desjejum','ceia'],batido_fruta:true}]}]};
 r=await fetch('/api/mapa',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 assert.equal((await r.json()).queued,true);assert.equal(NLOffline.pendentes(),1);
 r=await fetch(url);cached=await r.json();assert.equal(cached.linhas[0].nome,'Paciente alterado');
 assert.equal(cached.linhas[0].suplementos[0].qtd_dia,200);
 NLOffline.set('user',JSON.stringify({usuario:{id:1,nome:'Copa'},hoje:'2026-11-22'}));
 r=await fetch('/api/eu');const eu=await r.json();assert.equal(eu.usuario.id,1);assert.equal(eu.__offline,true);
 NLOffline.clearData();assert.equal(NLOffline.pendentes(),0);
 console.log('OK');
})().catch(e=>{console.error(e);process.exit(1)});
"""
        with tempfile.TemporaryDirectory() as tmp:
            js = Path(tmp) / "teste.js"
            js.write_text(prelude + self.offline_js + verificacao, encoding="utf-8")
            r = subprocess.run([node, str(js)], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("OK", r.stdout)

    def test_recebimento_almoxarifado_atualiza_saldo_local_e_fica_na_fila(self):
        node = self.node()
        prelude = r"""
const assert=require('assert');
global.window=global;global.addEventListener=()=>{};
global.location={href:'http://127.0.0.1:8765/'};
const store=new Map();
global.localStorage={getItem:k=>store.has(k)?store.get(k):null,setItem:(k,v)=>store.set(k,String(v)),removeItem:k=>store.delete(k)};
global.document={addEventListener(){},documentElement:{dataset:{},style:{setProperty(){}}},body:{appendChild(){},style:{}},querySelectorAll(){return []},createElement(){return {style:{},className:'',innerHTML:'',querySelector(){return {onclick:null,textContent:''}},remove(){}}}};
let online=true;
global.fetch=async (input,init={})=>{
 if(!online)throw new TypeError('offline');
 const u=new URL(typeof input==='string'?input:input.url,location.href);
 if(u.pathname==='/api/estoque'&&(!init.method||init.method==='GET'))
  return new Response(JSON.stringify({linhas:[{id_item:7,nome:'Arroz',qtd:5}],estoque:'almox'}),{status:200});
 if(u.pathname==='/api/admin/almox/pedidos')
  return new Response(JSON.stringify({pedidos:[{id:11,id_item:7,qtd:12,status:'pendente'}]}),{status:200});
 return new Response(JSON.stringify({ok:true}),{status:200});
};
window.NL={isStaff:()=>false,token:()=>'',userId:()=>4};
"""
        verificacao = r"""
(async()=>{
 const estoque='/api/estoque?estoque=almox&data=2026-12-02';
 const pedidos='/api/admin/almox/pedidos';
 await fetch(estoque);await fetch(pedidos);
 NLOffline.set('user',JSON.stringify({usuario:{id:4,nome:'Almox'},hoje:'2026-12-02'}));
 online=false;
 let r=await fetch('/api/estoque',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({estoque:'almox',data:'2026-12-02',linhas:[{id_item:7,qtd:9}]})});
 assert.equal((await r.json()).queued,true);
 r=await fetch(estoque);let atual=await r.json();assert.equal(atual.linhas[0].qtd,9);
 r=await fetch('/api/estoque/reposicao',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({estoque:'almox',data:'2026-12-02',id_item:7,qtd:3,origem:'externo'})});
 assert.equal((await r.json()).queued,true);
 r=await fetch(estoque);atual=await r.json();assert.equal(atual.linhas[0].qtd,12);
 r=await fetch('/api/admin/almox/pedidos/11/receber',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({data:'2026-12-02'})});
 assert.equal((await r.json()).queued,true);
 r=await fetch(estoque);atual=await r.json();assert.equal(atual.linhas[0].qtd,24);
 r=await fetch(pedidos);const lista=await r.json();assert.equal(lista.pedidos[0].status,'recebido_offline_pendente');
 assert.equal(NLOffline.pendentes(),3);
 console.log('OK');
})().catch(e=>{console.error(e);process.exit(1)});
"""
        with tempfile.TemporaryDirectory() as tmp:
            js = Path(tmp) / "estoque_offline.js"
            js.write_text(prelude + self.offline_js + verificacao, encoding="utf-8")
            resultado = subprocess.run([node, str(js)], capture_output=True, text=True, timeout=30)
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        self.assertIn("OK", resultado.stdout)

    def test_orientacoes_com_imagens_dinamicas_continuam_disponiveis_offline(self):
        node = self.node()
        prelude = r"""
const assert=require('assert');
global.window=global;global.addEventListener=()=>{};
global.location={href:'http://127.0.0.1:8765/'};
const store=new Map();
global.localStorage={getItem:k=>store.has(k)?store.get(k):null,setItem:(k,v)=>store.set(k,String(v)),removeItem:k=>store.delete(k)};
global.document={addEventListener(){},documentElement:{dataset:{},style:{setProperty(){}}},body:{appendChild(){},style:{}},querySelectorAll(){return []},createElement(){return {style:{},className:'',innerHTML:'',querySelector(){return {onclick:null,textContent:''}},remove(){}}}};
let online=true;
const orientacoes={orientacoes:[{id:7,titulo:'Orientação com figura',blocos:[
 {tipo:'texto',texto:'Confira o preparo.'},
 {tipo:'imagem',mime:'image/png',data:'BASE64-IMAGEM-DE-TESTE',legenda:'Imagem local'}
]}]};
global.fetch=async (input,init={})=>{
 if(!online)throw new TypeError('offline');
 const u=new URL(typeof input==='string'?input:input.url,location.href);
 if(u.pathname==='/api/orientacoes')
  return new Response(JSON.stringify(orientacoes),{status:200,headers:{'Content-Type':'application/json'}});
 return new Response(JSON.stringify({ok:true}),{status:200,headers:{'Content-Type':'application/json'}});
};
window.NL={isStaff:()=>true,token:()=>'',userId:()=>1};
"""
        verificacao = r"""
(async()=>{
 let r=await fetch('/api/orientacoes?cache_usuario=1%7Cadmin%7C');
 let onlineData=await r.json();
 assert.equal(onlineData.orientacoes[0].blocos[1].data,'BASE64-IMAGEM-DE-TESTE');
 online=false;
 r=await fetch('/api/orientacoes?cache_usuario=1%7Cadmin%7C');
 const offlineData=await r.json();
 assert.equal(offlineData.__offline,true);
 assert.equal(offlineData.orientacoes[0].blocos[1].mime,'image/png');
 assert.equal(offlineData.orientacoes[0].blocos[1].data,'BASE64-IMAGEM-DE-TESTE');
 assert.equal(offlineData.orientacoes[0].blocos[1].legenda,'Imagem local');
 let contaDiferenteRecebeuCache=false;
 try{await fetch('/api/orientacoes?cache_usuario=1%7Ccopa%7C');}catch(e){contaDiferenteRecebeuCache=true;}
 assert.equal(contaDiferenteRecebeuCache,true,'O cache de orientações não pode atravessar contas diferentes.');
 console.log('OK');
})().catch(e=>{console.error(e);process.exit(1)});
"""
        with tempfile.TemporaryDirectory() as tmp:
            js = Path(tmp) / "orientacoes_offline.js"
            js.write_text(prelude + self.offline_js + verificacao, encoding="utf-8")
            resultado = subprocess.run([node, str(js)], capture_output=True, text=True, timeout=30)
        self.assertEqual(resultado.returncode, 0, resultado.stderr)
        self.assertIn("OK", resultado.stdout)

    def test_precarrega_mapas_dos_setores_acessiveis_e_saldo_almox(self):
        html = self.html
        self.assertIn("async function prepararCacheOffline(usuario, data, setores)", html)
        self.assertIn("prepararCacheOffline(u,hoje,(S.setores||[]).map(x=>({...x}))).catch(()=>{})", html)
        self.assertIn("const chaveCache=encodeURIComponent([S.u?.id||'local',S.u?.perfil||'',S.u?.id_setor||''].join('|'))", html)
        self.assertIn("const chaveCache=encodeURIComponent([usuario.id||'local',usuario.perfil||'',usuario.id_setor||''].join('|'))", html)
        self.assertIn("api('/api/orientacoes?cache_usuario='+chaveCache)", html)
        self.assertIn("const chaveCache=encodeURIComponent(String(S.u?.id||'local'))", html)
        self.assertIn("'/api/mapa?setor='+encodeURIComponent(setor.id)", html)
        self.assertIn("api('/api/estoque?estoque=almox&data='+encodeURIComponent(data||''))", html)
        self.assertIn("api('/api/admin/almox/pedidos')", html)
        self.assertIn("if(servidorReconectou)", html)
        self.assertIn("await prepararCacheOffline(usuarioReconectado,dataReconectada,setoresReconectados)", html)
        self.assertIn("if(S.aba==='mapa'||S.aba==='estoque')await ir(S.aba)", html)
        self.assertIn("refresh:async()=>{await ir(S.aba||'mapa');if(S.u)await prepararCacheOffline", html)
        self.assertIn("temPendenteMapa:(setor,data)=>queue().some", html)
        self.assertIn("temPendenteEstoque:()=>queue().some", html)
        self.assertIn("if(!mapaPendente)tarefas.push", html)
        self.assertIn("!estoquePendente", html)
        self.assertIn("if(servidorReconectou)", html)
        self.assertIn("await NLOffline.ready()", html)
        self.assertIn("for(let i=0;i<tarefas.length;i+=4)", html)

    def test_copa_com_setor_cadastrado_pode_escolher_todos_os_setores(self):
        # A Copa tem seletor próprio de setor, mesmo sem permissões de nutrição/admin.
        self.assertIn("S.u.perfil==='copa'||(S.u.perfil==='nutricionista'&&!S.u.id_setor)", self.html)
        self.assertIn("const copa=S.u?.perfil==='copa';", self.html)
        self.assertIn("if(!ehStaff()&&!copa)return '';", self.html)
        self.assertIn("if(tipo==='setor'&&escolheSetor())", self.html)
        self.assertIn("S.setores.map(s=>", self.html)


    def test_copa_exibe_campos_operacionais_e_oculta_edicao_clinica(self):
        html = self.html
        servidor = (ROOT / "mobile" / "servidor.py").read_text(encoding="utf-8")
        self.assertIn("const DIETAS_MAPA=[", html)
        self.assertNotIn("<datalist id=dietas>", html)
        self.assertIn("if(S.u?.perfil==='copa'||S.u?.perfil==='admin'){", html)
        self.assertIn("Atualização do mapa — todos os setores", html)
        self.assertIn("publicarMapaSetor", html)
        self.assertIn("function suplementosCopaHtml(l,P=[])", html)
        self.assertIn("function propostaMapaHtml(l,propostas=[])", html)
        self.assertIn("O mapa oficial deste leito permanece preservado.", html)
        self.assertIn("mapa.propostas", html)
        for campo in ("class=copa-sup-add", "class=copa-sup-volume", "class=copa-sup-ref",
                      "class=copa-sup-fruta", "class=copa-sup-diluido", "class=copa-sup-agua"):
            self.assertIn(campo, html)
        self.assertIn("Doses e diluições por administração:", html)
        self.assertIn("data-sup-json=", html)
        copa = html.split("function leitoCopaHtml(l,P=[]){", 1)[1].split("const leito=", 1)[0]
        for campo in ("Alergias e intolerâncias", "Infecção no trato urinário (ITU)",
                      "Preferências", "Aversões — não oferecer", "Acompanhante",
                      "Via de alimentação", "Consistência"):
            self.assertIn(campo, copa)
        self.assertIn("Paciente (nome)", copa)
        self.assertIn("input type=text class=nm maxlength=120", copa)
        self.assertIn("const conteudoPaciente=campoNome+", copa)
        self.assertNotIn("<select class=di>", copa)
        self.assertNotIn("class=v-tipo-dieta", copa)
        self.assertNotIn("class=sexo", copa)
        self.assertNotIn("class=diagnostico", copa)
        self.assertNotIn("Diagnóstico", copa)
        self.assertNotIn("Cor</b>", copa)
        self.assertNotIn("Sexo</b>", copa)
        self.assertIn('campos_permitidos_copa = {"alergias_intolerancias", "itu", "caracteristicas_copa_json"}', servidor)
        coleta = html.split("const coleta=(raiz=document)=>", 1)[1].split("\\nasync function vMenuDia()", 1)[0]
        self.assertIn("S.u?.perfil==='copa'?[...suplementosDoSnapshot(e)", coleta)
        self.assertIn("copa-sup-add:checked", coleta)
        self.assertIn("function coletaVisita(card)", html)
        self.assertIn("batido_fruta:!!wrap.querySelector('.copa-sup-fruta')?.checked", coleta)
        self.assertIn("function suplementosDoSnapshot(e)", html)

    def test_menu_do_dia_nao_depende_do_cache_de_producao_para_abrir_offline(self):
        self.assertIn("resposta.queued", self.html)
        self.assertIn("let registros=[];", self.html)
        self.assertIn("catch(_e){registros=[];}", self.html)

    def test_menu_do_dia_so_aparece_quando_ha_preparacoes_publicadas(self):
        self.assertIn("let abasAtivas=[...(ABAS[u.perfil]||[])]", self.html)
        self.assertIn("const menuHoje=await api('/api/menu-dia?data='+encodeURIComponent(S.data))", self.html)
        self.assertIn("if(!possuiPreparacoes)abasAtivas=abasAtivas.filter(a=>a[0]!=='menu')", self.html)
        self.assertIn("abasAtivas[0]?.[0]||'painel'", self.html)

    def test_interface_oferece_as_tres_acoes_de_sincronizacao(self):
        for texto in ("Enviar atualizações", "Adiar até o próximo acesso ao servidor",
                      "Reverter cópia local para a versão do servidor"):
            self.assertIn(texto, self.html)

    def test_apk_tem_fallback_local_e_cache_cifrado(self):
        java = JAVA.read_text(encoding="utf-8")
        bat = BAT.read_text(encoding="utf-8")
        self.assertIn('getAssets().open("index.html")', java)
        self.assertIn("loadDataWithBaseURL", java)
        self.assertIn("onReceivedHttpError", java)
        self.assertIn("isForMainFrame()", java)
        self.assertIn("onConsoleMessage", java)
        self.assertIn("NutriLabWebView", java)
        self.assertIn("Não foi possível abrir o NutriLab", self.html)
        self.assertIn("unhandledrejection", self.html)
        self.assertIn("Carregando a interface", self.html)
        self.assertIn("AES/GCM/NoPadding", java)
        for nome in ("diluicao.svg", "frutas.svg", "escala_aceitacao_alimentar.jpeg",
                     "escala_bristol.jpeg", "escala_urina_armstrong.png",
                     "etapa-1-agua.png", "etapa-2-adicionar-suplemento.png", "etapa-3-misturar.png"):
            self.assertIn(nome, java)
            self.assertIn(nome, bat)
        self.assertIn("if (caminho != null)", java)
        self.assertNotIn("if (offlineMode && caminho != null)", java)
        self.assertIn("AndroidKeyStore", java)
        self.assertIn('getAssets().open("jsQR.js")', java)
        self.assertIn(r"%RAIZ%\mobile\static\jsQR.js", bat)
        self.assertIn(r"%RAIZ%\mobile\static\index.html", bat)
        self.assertIn("--release 8", bat)
        self.assertIn('-classpath "%AJAR%;%ZXING%"', bat)
        self.assertIn("QRScannerActivity.java", bat)
        self.assertIn("ZXINGURL", bat)
        self.assertNotIn("-bootclasspath", bat)
        # Uma única fonte versionada; os builds CI/local geram o asset dentro do APK.
        asset = ROOT / "mobile" / "android" / "app" / "assets" / "index.html"
        self.assertFalse(asset.exists(), "Não manter segunda cópia versionada de index.html")
        builder = (ROOT / "tools" / "mobile" / "build_apk_ci.py").read_text(encoding="utf-8")
        self.assertIn('shutil.copy2(STATIC, app / "assets" / "index.html")', builder)
        self.assertIn('shutil.copy2(JSQR, app / "assets" / "jsQR.js")', builder)
        self.assertIn('copy /y "%RAIZ%\\mobile\\static\\index.html" "%APP%\\assets\\index.html"', bat)
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("setup-android@v4", release)
        self.assertIn("QRScannerActivity.java", release)
        self.assertIn("zxing-core-3.4.1.jar", release)
        self.assertIn('cp mobile/static/jsQR.js "$WORK/app/assets/jsQR.js"', release)
        for nome in ("diluicao.svg", "frutas.svg", "escala_aceitacao_alimentar.jpeg",
                     "escala_bristol.jpeg", "escala_urina_armstrong.png",
                     "etapa-1-agua.png", "etapa-2-adicionar-suplemento.png", "etapa-3-misturar.png"):
            self.assertIn(nome, release)
        self.assertIn("--release 8 -classpath", release)
        self.assertNotIn("-bootclasspath", release)
        self.assertIn('tags: ["v*"]', release)
        workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("apk-java:", workflow)
        self.assertIn("android-34", workflow)


    def test_login_mobile_oferece_qr_e_apk_tem_leitor_nativo(self):
        self.assertIn("Escanear QR code", self.html)
        self.assertIn("Android.escanearQR()", self.html)
        self.assertIn("nutrilab-server", self.html)
        self.assertIn("Prazo médio de reposição dos insumos", self.html)
        self.assertIn("carregaPrazos", self.html)
        self.assertIn("novoPedidoMobile", self.html)
        self.assertIn('/static/jsQR.js', self.html)
        jsqr = ROOT / "mobile" / "static" / "jsQR.js"
        self.assertTrue(jsqr.is_file())
        scanner = JAVA.parent / "QRScannerActivity.java"
        self.assertTrue(scanner.is_file(), "O APK precisa do leitor QR nativo para funcionar em HTTP local.")
        java = scanner.read_text(encoding="utf-8")
        self.assertIn("MultiFormatReader", java)
        self.assertIn("Camera.open()", java)
        aviso_terceiros = ROOT / "mobile" / "android" / "app" / "assets" / "THIRD_PARTY_NOTICES.txt"
        self.assertTrue(aviso_terceiros.is_file(), "A licença do ZXing deve acompanhar o APK.")
        manifest = (ROOT / "mobile" / "android" / "app" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:name=".QRScannerActivity"', manifest)


    def test_sintaxe_do_decodificador_qr_offline(self):
        node = self.node()
        jsqr = ROOT / "mobile" / "static" / "jsQR.js"
        r = subprocess.run([node, "--check", str(jsqr)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


    def test_falha_no_armazenamento_cifrado_nao_confirma_fila_offline(self):
        node = self.node()
        prelude = r"""
const assert=require('assert');
global.window=global;global.addEventListener=()=>{};
global.location={href:'http://127.0.0.1:8765/'};
const store=new Map();
global.localStorage={getItem:k=>store.has(k)?store.get(k):null,setItem:(k,v)=>store.set(k,String(v)),removeItem:k=>store.delete(k)};
global.document={addEventListener(){},documentElement:{dataset:{},style:{setProperty(){}}},body:{appendChild(){},style:{}},querySelectorAll(){return []},createElement(){return {style:{},className:'',innerHTML:'',querySelector(){return {onclick:null,textContent:''}},remove(){}}}};
global.Android={cacheGet:()=>'',cacheSet:()=>false};
global.fetch=async()=>{throw new TypeError('offline')};
window.NL={isStaff:()=>false,token:()=>'',userId:()=>1};
"""
        verificacao = r"""
(async()=>{
 const body={setor:1,data:'2026-11-22',linhas:[]};
 let erro=null;
 try{await fetch('/api/mapa',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})}
 catch(e){erro=e}
 assert(erro,'A operação não pode ser confirmada quando o armazenamento falha');
 assert.match(erro.message,/salvar a fila offline com segurança/i);
 assert.equal(store.has('nl:queue'),false,'Não deve usar armazenamento local sem criptografia como fallback');
 console.log('OK');
})().catch(e=>{console.error(e);process.exit(1)});
"""
        with tempfile.TemporaryDirectory() as tmp:
            js = Path(tmp) / "teste-cache-seguro.js"
            js.write_text(prelude + self.offline_js + verificacao, encoding="utf-8")
            r = subprocess.run([node, str(js)], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("OK", r.stdout)


@unittest.skipUnless(
    sv is not None and all(hasattr(sv, n) for n in ("preparar_banco", "post_mapa", "exportar")),
    "servidor mobile não disponível",
)
class TestBackendMobileSemAparelho(unittest.TestCase):
    """Exercita o backend completo em SQLite, sem câmera, APK ou rede."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nutrilab-backend-mobile-")
        self.desktop = os.path.join(self.tmp, "desktop.db")
        self.mobile = os.path.join(self.tmp, "mobile.db")
        self.addCleanup(shutil.rmtree, self.tmp, True)

        mdb.inicializar(self.desktop)
        mdb.criar_setor(self.desktop, "Clinica A")
        sid = next(
            s["id_setor"] for s in mdb.listar_setores(self.desktop)
            if s["nome"] == "Clinica A"
        )
        mdb.criar_leitos_sequencia(self.desktop, sid, "A", 1, 2)
        self.leitos = {
            l["codigo"]: l["id_leito"]
            for l in mdb.listar_leitos(self.desktop, sid)
        }
        sv.preparar_banco(self.mobile)

    def _salvar(self, nome="Paciente Teste", idade=72):
        mdb.salvar_registro(self.desktop, {
            "data": "2026-11-25",
            "id_leito": self.leitos["A01"],
            "nome_paciente": nome,
            "idade_anos": idade,
            "consistencia": "Pastosa",
            "dm": 1,
        })

    def test_desktop_server_export_roundtrip_sem_aparelho(self):
        """Desktop -> servidor -> exportação é validado somente com bancos locais."""
        self._salvar()

        resultado = im.enviar_mapa(self.desktop, self.mobile, "2026-11-25")
        self.assertTrue(any(x["setor"] == "Clinica A" for x in resultado))

        exportado = im.ler_mobile(self.mobile, "2026-11-25")
        setor = next(x for x in exportado["setores"] if x["nome"] == "Clinica A")
        leitos = [x for x in exportado["leitos"] if x["id_setor"] == setor["id"]]
        mapa = [x for x in exportado["mapa"] if x["id_setor"] == setor["id"]]
        self.assertEqual(len(leitos), 2)
        self.assertEqual(len(mapa), 2)
        paciente = next(x for x in mapa if x["codigo"] == "A01")
        vazio = next(x for x in mapa if x["codigo"] == "A02")

        self.assertEqual(paciente["nome"], "Paciente Teste")
        self.assertEqual(paciente["idade_anos"], 72)
        self.assertEqual(paciente["consistencia"], "Pastosa")
        self.assertEqual(vazio["nome"], "")
        self.assertEqual(vazio["ocupado"], 0)

    def test_proposta_da_copa_e_aprovacao_sem_celular(self):
        """Uma alteração de perfil Copa percorre proposta -> aprovação sem dispositivo."""
        self._salvar("Paciente Original", 70)
        im.enviar_mapa(self.desktop, self.mobile, "2026-11-25")

        c = sv.conectar(self.mobile)
        try:
            sv.criar_usuario(c, "copa_teste", "Copa Teste", "copa", None, "senha123")
            c.commit()
            copa = dict(c.execute(
                "SELECT * FROM usuarios WHERE login='copa_teste'"
            ).fetchone())
            sid = c.execute(
                "SELECT id FROM setores WHERE nome='Clinica A'"
            ).fetchone()["id"]
            lid = c.execute(
                "SELECT id FROM leitos WHERE id_setor=? AND codigo='A01'",
                (sid,),
            ).fetchone()["id"]

            linhas = [{
                "id_leito": lid,
                "nome": "Paciente Corrigido",
                "idade_anos": 71,
                "idade_meses": None,
                "ocupado": 1,
                "acompanhante": 0,
                "dieta": "Pastosa",
                "diagnostico": "",
                "pref_sim": "",
                "pref_nao": "",
                "cor": "",
                "consistencia": "Pastosa",
                "via": "Oral",
                "dm": 1,
                "has": 0,
                "laxativa": 0,
                "constipante": 0,
                "drc": 0,
                "suplementos_json": "[]",
                "atualizado_em": "2026-11-25T10:00:00-03:00",
            }]
            res = sv.post_mapa(
                c, copa, {"id": sid, "nome": "Clinica A"},
                "2026-11-25", linhas
            )
            self.assertEqual(res["pendente"], 1)
            c.commit()
        finally:
            c.close()

        exportado = im.ler_mobile(self.mobile, "2026-11-25")
        propostas = im.propostas_mapa(self.desktop, exportado)

        self.assertEqual(len(propostas), 1)
        self.assertIn("nome_paciente", propostas[0]["campos"])

        aplicado = im.aplicar_mapa(
            self.desktop, propostas, mobile_db=self.mobile
        )
        self.assertEqual(aplicado, {"aplicados": 1, "erros": []})
        self.assertEqual(
            mdb.obter_registro(
                self.desktop, "2026-11-25", self.leitos["A01"]
            )["nome_paciente"],
            "Paciente Corrigido",
        )

    def test_reenvio_e_idempotencia_sem_aparelho(self):
        """Repetir o envio local simula reconexão/reenvio sem duplicar setores ou leitos."""
        self._salvar()
        im.enviar_mapa(self.desktop, self.mobile, "2026-11-25")

        with closing(sv.conectar(self.mobile)) as c:
            setor_id = c.execute("SELECT id FROM setores WHERE nome='Clinica A'").fetchone()["id"]
            antes = {
                "setores": c.execute("SELECT COUNT(*) FROM setores").fetchone()[0],
                "leitos": c.execute("SELECT COUNT(*) FROM leitos WHERE id_setor=?", (setor_id,)).fetchone()[0],
                "mapa": c.execute("SELECT COUNT(*) FROM mapa_dia WHERE id_leito IN (SELECT id FROM leitos WHERE id_setor=?)", (setor_id,)).fetchone()[0],
            }

        im.enviar_mapa(self.desktop, self.mobile, "2026-11-25")

        with closing(sv.conectar(self.mobile)) as c:
            depois = {
                "setores": c.execute("SELECT COUNT(*) FROM setores").fetchone()[0],
                "leitos": c.execute("SELECT COUNT(*) FROM leitos WHERE id_setor=?", (setor_id,)).fetchone()[0],
                "mapa": c.execute("SELECT COUNT(*) FROM mapa_dia WHERE id_leito IN (SELECT id FROM leitos WHERE id_setor=?)", (setor_id,)).fetchone()[0],
            }
            self.assertEqual(depois, antes)
            self.assertEqual(antes["leitos"], 2)


if __name__ == "__main__":
    unittest.main()


class TestPersistenciaOfflineFirst(unittest.TestCase):
    def test_mapa_e_persistido_antes_de_qualquer_envio_online(self):
        html = HTML.read_text(encoding="utf-8")
        inicio = html.index("const rota=path.split('?')[0];", html.index("window.fetch=async function"))
        fim = html.index("\n      }", html.index("return jsonResponse({ok:true,offline:true,queued:true,salvo_localmente:true});", inicio))
        bloco = html[inicio:fim]
        self.assertIn("'/api/refeicoes/status'", bloco)
        self.assertIn("'/api/refeicoes/permanencia'", bloco)
        self.assertLess(bloco.index("guardarFila(rota,body);"),
                        bloco.index("setTimeout(()=>{ready()"))
        self.assertIn("salvo_localmente:true", bloco)

    def test_fila_so_e_removida_apos_confirmacao_http(self):
        html = HTML.read_text(encoding="utf-8")
        inicio = html.index("async function enviarAutomaticamente(q)")
        fim = html.index("async function ready()", inicio)
        bloco = html[inicio:fim]
        self.assertLess(bloco.index("if(!r.ok)throw new Error"),
                        bloco.index("atual.splice(ix,1)"))
        self.assertIn("if(!write('queue',JSON.stringify(atual)))", bloco)

    def test_android_confirma_gravacao_duravel_da_fila(self):
        java = JAVA.read_text(encoding="utf-8")
        inicio = java.index("public boolean cacheSet")
        fim = java.index("@JavascriptInterface", inicio + 30)
        bloco = java[inicio:fim]
        self.assertIn('"queue".equals(chave)', bloco)
        self.assertIn("return editor.commit()", bloco)
