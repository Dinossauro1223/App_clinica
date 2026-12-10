/* Sincronização global da Copa: envio e recebimento sempre confirmados pelo usuário. */
(function(){
  'use strict';

  const $id=id=>document.getElementById(id);
  const safe=v=>String(v==null?'':v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let busy=false,checking=false,lastCheckAt=0,receiveState={groups:[],errors:[],unknown:0};
  let checkTimer=null,modal=null;

  function isCopa(){return !!(typeof S!=='undefined'&&S.u&&S.u.perfil==='copa'&&window.NLOffline)}
  function queue(){return NLOffline.fila?NLOffline.fila():[]}
  function mapUrl(setor,data){return '/api/mapa?setor='+encodeURIComponent(setor)+'&data='+encodeURIComponent(data||'')}
  function setorNome(id){const s=(S.setores||[]).find(x=>String(x.id)===String(id));return s?s.nome:'Setor '+id}
  function tipoMudanca(tipo){
    return tipo==='novo'?'novo paciente/leito':tipo==='removido'?'leito removido ou liberado':tipo==='sem_base'?'incluído no envio (sem comparação)':'informações alteradas';
  }
  function rotuloLeito(item){
    const codigo=item.codigo||('ID '+item.id_leito);
    const nome=String(item.nome||'').trim();
    return '<li><b>Leito '+safe(codigo)+'</b> — '+safe(tipoMudanca(item.tipo))+(nome?' · '+safe(nome):'')+'</li>';
  }
  function operacaoLabel(path){
    if(path==='/api/refeicoes')return 'registros de refeições';
    if(path==='/api/estoque'||path==='/api/estoque/reposicao'||path.startsWith('/api/admin/almox/pedidos/'))return 'registros de estoque e movimentações';
    if(path==='/api/mapa')return 'alterações do mapa';
    return 'outras operações';
  }
  function assinaturaFila(q){
    return (q||[]).map(x=>String(x.operationId||'')+'|'+String(x.path||'')+'|'+String(x.criado_em||'')).sort().join('||');
  }

  function resumoEnvio(){
    const q=queue(),grupos=new Map(),outros={};
    for(const item of q){
      if(item.path==='/api/mapa'){
        const id=String(item.body&&item.body.setor||'');
        const data=String(item.body&&item.body.data||S.data||'');
        const key=id+'|'+data;
        if(!grupos.has(key))grupos.set(key,{id,data,nome:setorNome(id),leitos:[],semBase:false});
        const grupo=grupos.get(key);
        if(item.base&&Object.keys(item.base).length){
          const antes=Object.values(item.base);
          const mudancas=NLOffline.diferencasMapa(antes,item.body.linhas||[],true);
          grupo.leitos.push(...mudancas);
        }else{
          grupo.semBase=true;
          grupo.leitos.push(...(item.body.linhas||[]).map(l=>({
            id_leito:String(l.id_leito),codigo:l.codigo||'',nome:l.nome||'',tipo:'sem_base'
          })));
        }
      }else{
        const label=operacaoLabel(item.path);
        outros[label]=(outros[label]||0)+1;
      }
    }
    const lista=[...grupos.values()].map(g=>{
      const unicos=new Map();
      for(const l of g.leitos)unicos.set(String(l.id_leito),l);
      g.leitos=[...unicos.values()].sort((a,b)=>String(a.codigo||a.id_leito).localeCompare(String(b.codigo||b.id_leito),'pt-BR',{numeric:true}));
      return g;
    }).sort((a,b)=>a.nome.localeCompare(b.nome,'pt-BR'));
    return {q,grupos:lista,outros,leitos:lista.reduce((n,g)=>n+g.leitos.length,0),semBase:lista.some(g=>g.semBase)};
  }

  function atualizarPainel(){
    const panel=$id('sync-copa');
    if(!panel)return;
    const ativo=isCopa();
    panel.hidden=!ativo;
    if(!ativo)return;
    const envio=resumoEnvio();
    const receber=(receiveState.groups||[]).reduce((n,g)=>n+(g.mudancas||[]).length,0);
    const desconhecido=(receiveState.unknown||0)>0;
    const sendBtn=$id('sync-enviar'),receiveBtn=$id('sync-receber');
    const sendBadge=$id('sync-envio-badge'),receiveBadge=$id('sync-receber-badge');
    const sendCount=$id('sync-envio-count'),receiveCount=$id('sync-receber-count');
    if(sendBtn){
      sendBtn.classList.toggle('pendente',envio.q.length>0);
      sendBtn.disabled=busy||checking;
    }
    if(sendBadge)sendBadge.hidden=envio.q.length===0;
    if(sendCount)sendCount.textContent=envio.q.length?(envio.leitos?envio.leitos+' leito(s)':envio.q.length+' operação(ões)'):'Tudo enviado';
    if(receiveBtn){
      receiveBtn.classList.toggle('pendente',receber>0||desconhecido);
      receiveBtn.disabled=busy||checking;
    }
    if(receiveBadge)receiveBadge.hidden=receber===0&&!desconhecido;
    if(receiveCount)receiveCount.textContent=receber?receber+' leito(s)':desconhecido?'Conferência pendente':'Tudo atualizado';
    const info=$id('sync-info');
    if(info){
      if(!S.servidorOnline)info.textContent='Sem conexão com o servidor. As alterações permanecem neste aparelho; envie ou receba quando a conexão voltar.';
      else if(checking)info.textContent='Conferindo as atualizações de todos os setores…';
      else if(receiveState.errors.length)info.textContent='Não foi possível conferir '+receiveState.errors.length+' setor(es). A conferência será repetida quando o servidor estiver disponível.';
      else if(envio.q.length&&receber)info.textContent=envio.q.length+' envio(s) pendente(s) e '+receber+' atualização(ões) aguardando recebimento.';
      else if(envio.q.length)info.textContent='Há alterações locais. Confira os leitos e confirme o envio para todos os setores.';
      else if(receber)info.textContent='Há atualizações no servidor. Confira os leitos e confirme o recebimento.';
      else if(desconhecido)info.textContent='Há setores com alterações locais cuja comparação não foi possível. Envie essas alterações antes de receber.';
      else info.textContent='Todos os setores conferidos. Não há alterações pendentes de envio ou recebimento.';
    }
  }

  async function fetchMapa(setor,data){
    const url=mapUrl(setor,data);
    const headers={'Cache-Control':'no-cache'};
    if(S.tok)headers.Authorization='Bearer '+S.tok;
    const response=await NLOffline.requestOnline(url,{method:'GET',cache:'no-store',headers});
    if(response.status===401){
      if(window.NL&&window.NL.expired)window.NL.expired();
      throw new Error('Sessão expirada. Entre novamente.');
    }
    const body=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(body.erro||'Não foi possível consultar o mapa do servidor.');
    return {url,body};
  }

  async function verificarRecebimentos(forcar){
    if(!isCopa()||checking)return receiveState;
    const agora=Date.now();
    if(!forcar&&agora-lastCheckAt<45000)return receiveState;
    if(!S.servidorOnline)return receiveState;
    checking=true;
    atualizarPainel();
    const atual=queue().filter(x=>x.path==='/api/mapa');
    const gruposLocais=new Map();
    atual.forEach(x=>{
      const id=String(x.body&&x.body.setor||'');
      const data=String(x.body&&x.body.data||S.data||'');
      const key=id+'|'+data;
      if(!gruposLocais.has(key))gruposLocais.set(key,[]);
      gruposLocais.get(key).push(x);
    });
    const setores=(S.setores||[]).filter(x=>x&&x.id);
    const grupos=[],errors=[];
    let unknown=0;
    try{
      for(let i=0;i<setores.length;i+=4){
        const lote=await Promise.all(setores.slice(i,i+4).map(async setor=>{
          try{
            const data=S.data||S.hoje;
            const {url,body}=await fetchMapa(setor.id,data);
            const localRaw=NLOffline.get('GET:'+url);
            let local=null;
            try{local=localRaw?JSON.parse(localRaw):null}catch(e){}
            const pendentes=gruposLocais.get(String(setor.id)+'|'+String(data))||[];
            let base=local&&Array.isArray(local.linhas)?local.linhas:null;
            let semComparacao=false;
            if(pendentes.length){
              const primeira=pendentes[0];
              if(primeira.base&&Object.keys(primeira.base).length)base=Object.values(primeira.base);
              else semComparacao=true;
            }
            // Primeiro acesso ou instalação sem snapshot: oferecer o mapa remoto
            // completo como carga inicial. A cópia só é gravada após confirmação explícita.
            if(!local&&!pendentes.length){
              semComparacao=true;
            }
            if(semComparacao){
              const inicial=pendentes.length?[]:(body.linhas||[]).map(l=>({
                id_leito:String(l.id_leito),codigo:l.codigo||'',nome:l.nome||'',tipo:'sem_base'
              }));
              return {id:setor.id,nome:setor.nome,url,remoto:body,mudancas:inicial,bloqueado:pendentes.length>0,
                semComparacao:true,operacoesLocais:pendentes.length};
            }
            const mudancas=NLOffline.diferencasMapa(base||[],body.linhas||[],true);
            if(mudancas.length||pendentes.length){
              return {id:setor.id,nome:setor.nome,url,remoto:body,mudancas,bloqueado:pendentes.length>0,semComparacao:false,
                motivo:pendentes.length?'Há alterações locais deste setor ainda não enviadas.':'',
                operacoesLocais:pendentes.length};
            }
            return null;
          }catch(e){
            return {erro:e.message,nome:setor.nome,id:setor.id};
          }
        }));
        for(const item of lote){
          if(!item)continue;
          if(item.erro){errors.push(item);continue;}
          if(item.semComparacao)unknown++;
          if(item.mudancas.length||item.semComparacao)grupos.push(item);
        }
      }
    }finally{
      lastCheckAt=Date.now();
      checking=false;
      receiveState={groups:grupos,errors,unknown};
      atualizarPainel();
    }
    return receiveState;
  }

  function criarModal(titulo,conteudo,botoes){
    fecharModal();
    modal=document.createElement('div');
    modal.className='modal';
    modal.id='sync-copa-modal';
    modal.setAttribute('role','presentation');
    modal.innerHTML='<div class="caixa" role="dialog" aria-modal="true" aria-labelledby="sync-modal-titulo">'
      +'<h2 id="sync-modal-titulo" style="margin-top:0">'+safe(titulo)+'</h2>'
      +conteudo
      +'<div style="display:grid;gap:8px;margin-top:16px">'+botoes+'</div>'
      +'<p id="sync-modal-msg" class="mini" role="status"></p></div>';
    document.body.appendChild(modal);
    return modal;
  }
  function fecharModal(){if(modal){modal.remove();modal=null}}
  function listaGrupos(grupos,opcoes){
    if(!grupos.length)return '<p class=mini>Nenhuma alteração de leito foi identificada.</p>';
    return grupos.map(g=>{
      const linhas=g.mudancas||g.leitos||[];
      return '<section style="border-top:1px solid var(--linha);padding-top:8px;margin-top:8px">'
        +'<b>'+safe(g.nome)+' · '+linhas.length+' leito(s)</b>'
        +'<ul>'+linhas.slice(0,120).map(rotuloLeito).join('')+'</ul>'
        +(linhas.length>120?'<p class=mini>Mais '+(linhas.length-120)+' leito(s) neste setor.</p>':'')
        +(g.semBase||g.semComparacao?'<p class=mini>Não havia uma cópia anterior completa. A comparação individual não é possível.</p>':'')
        +(g.bloqueado?'<p class=mini style="color:var(--alerta);font-weight:700">Não será substituído: há alterações locais deste setor ainda não enviadas. Envie primeiro para evitar perda de dados.</p>':'')
        +'</section>';
    }).join('');
  }

  async function enviarAgora(){
    if(!isCopa()||busy)return;
    const resumo=resumoEnvio();
    if(!resumo.q.length){
      aviso('Não há alterações pendentes para enviar.',false);
      atualizarPainel();
      return;
    }
    let conflitos=null;
    try{conflitos=await NLOffline.verificarConflitos(resumo.q)}catch(e){}
    let avisoConflito='';
    const bloqueadoConferencia=conflitos===null||conflitos<0;
    if(conflitos===null)avisoConflito='<p class=mini style="color:var(--alerta);font-weight:700">Envio bloqueado: não foi possível comparar a cópia local com o servidor. As alterações permanecem salvas neste aparelho.</p>';
    else if(conflitos<0)avisoConflito='<p class=mini style="color:var(--alerta);font-weight:700">Envio bloqueado: não havia uma cópia anterior completa para comparar. As alterações permanecem salvas neste aparelho.</p>';
    else if(conflitos>0)avisoConflito='<p class=mini style="color:var(--alerta);font-weight:700">O servidor apresenta '+conflitos+' divergência(s) desde a última cópia local. As versões local e remota serão preservadas no histórico deste aparelho se você confirmar o envio.</p>';
    const outros=Object.entries(resumo.outros).map(([nome,n])=>'<li>'+n+' '+safe(nome)+'</li>').join('');
    const conteudo='<p>Confirme o envio de todas as alterações locais de todos os setores disponíveis para esta conta.</p>'
      +'<p><b>'+resumo.leitos+' leito(s) com diferença identificada</b> em '+resumo.grupos.length+' setor(es). '+resumo.q.length+' operação(ões) serão processadas.</p>'
      +listaGrupos(resumo.grupos,{})
      +(resumo.semBase?'<p class=mini>Alguns setores não tinham uma cópia anterior completa; os leitos apresentados fazem parte do pacote, mas não foi possível afirmar quais campos mudaram.</p>':'')
      +(outros?'<p><b>Outros registros da fila offline</b></p><ul>'+outros+'</ul>':'')
      +(conflitos!==0&&conflitos!==null&&NLOffline.detalhesConflitos?NLOffline.detalhesConflitos():'')
      +avisoConflito
      +(!S.servidorOnline?'<p style="color:var(--alerta);font-weight:700">O servidor está desconectado. O envio só poderá ocorrer após reconectar.</p>':'');
    const m=criarModal('Confirmar envio para todos os setores',conteudo,
      '<button type=button class=btn id=sync-confirmar-envio '+(!S.servidorOnline||bloqueadoConferencia?'disabled':'')+'>Confirmar envio</button>'
      +'<button type=button class="btn sec" id=sync-cancelar>Voltar sem enviar</button>');
    const confirmacao=assinaturaFila(resumo.q);
    m.querySelector('#sync-cancelar').onclick=fecharModal;
    m.querySelector('#sync-confirmar-envio').onclick=async()=>{
      const atual=queue();
      if(assinaturaFila(atual)!==confirmacao){
        const msg=$id('sync-modal-msg');if(msg)msg.textContent='A lista de alterações foi modificada. Feche esta confirmação e confira novamente.';
        return;
      }
      if(!S.servidorOnline){const msg=$id('sync-modal-msg');if(msg)msg.textContent='Reconecte ao servidor antes de enviar.';return;}
      if(bloqueadoConferencia){const msg=$id('sync-modal-msg');if(msg)msg.textContent='Envio bloqueado: atualize a comparação com o servidor antes de tentar novamente.';return;}
      fecharModal();busy=true;atualizarPainel();
      try{
        if(conflitos>0)NLOffline.arquivarConflitos('copa_confirmou_envio_local');
        const resultado=await NLOffline.enviarAgora();
        if(!resultado.ok)throw new Error(resultado.erro||'Parte das alterações ainda não foi confirmada pelo servidor.');
        await verificarRecebimentos(true);
        if(S.aba==='mapa')await ir('mapa');
        aviso('Envio concluído. '+resultado.enviados+' operação(ões) confirmadas pelo servidor.',false);
      }catch(e){aviso(e.message||'Não foi possível concluir o envio.',true);}
      finally{busy=false;atualizarPainel();}
    };
  }

  async function receberAgora(){
    if(!isCopa()||busy)return;
    if(!S.servidorOnline){
      aviso('O servidor está desconectado. As atualizações poderão ser conferidas quando a conexão voltar.',true);
      return;
    }
    await verificarRecebimentos(true);
    const grupos=receiveState.groups||[];
    const alteracoes=grupos.reduce((n,g)=>n+(g.mudancas||[]).length,0);
    const elegiveis=grupos.filter(g=>!g.bloqueado&&(g.mudancas.length||g.semComparacao));
    const totalElegivel=elegiveis.reduce((n,g)=>n+(g.semComparacao?(g.remoto.linhas||[]).length:g.mudancas.length),0);
    if(!alteracoes&&!receiveState.unknown&&!elegiveis.length){
      aviso(receiveState.errors.length?'Não foi possível conferir todos os setores. A operação será repetida.':'Todos os setores já estão atualizados neste aparelho.',!!receiveState.errors.length);
      return;
    }
    const conteudo='<p>Estas são as alterações encontradas no servidor em comparação com a última cópia aceita neste aparelho.</p>'
      +'<p><b>'+alteracoes+' leito(s) com diferenças</b> e '+elegiveis.filter(g=>g.semComparacao).length+' setor(es) sem cópia local anterior, em '+grupos.length+' setor(es) consultados.</p>'
      +listaGrupos(grupos,{})
      +(receiveState.unknown?'<p class=mini>Em '+receiveState.unknown+' setor(es), será oferecida a carga inicial completa do mapa do servidor. Confira os leitos antes de confirmar.</p>':'')
      +(receiveState.errors.length?'<p class=mini style="color:var(--alerta)">Não foi possível consultar '+receiveState.errors.length+' setor(es). Eles não serão alterados nesta operação.</p>':'')
      +(totalElegivel<alteracoes?'<p class=mini>Somente os setores sem alterações locais pendentes poderão ser recebidos agora.</p>':'')
      +'<p>As cópias locais só serão substituídas depois de confirmar abaixo.</p>';
    const m=criarModal('Confirmar recebimento das atualizações',conteudo,
      '<button type=button class=btn id=sync-confirmar-recebimento '+(!elegiveis.length?'disabled':'')+'>Receber mapa completo ('+totalElegivel+' leito(s))</button>'
      +'<button type=button class="btn sec" id=sync-cancelar>Voltar sem receber</button>');
    m.querySelector('#sync-cancelar').onclick=fecharModal;
    const assinaturaGrupos=lista=>(lista||[]).map(g=>String(g.id)+'|'+JSON.stringify(g.remoto||{})+'|'+(g.bloqueado?'1':'0')).sort().join('||');
    const assinaturaExibida=assinaturaGrupos(grupos);
    m.querySelector('#sync-confirmar-recebimento').onclick=async()=>{
      const botaoConfirmacao=m.querySelector('#sync-confirmar-recebimento');
      if(botaoConfirmacao)botaoConfirmacao.disabled=true;
      // Confere novamente o servidor: se os dados mudaram desde a tela de confirmação,
      // nada é aplicado até que a equipe confira a lista atualizada.
      await verificarRecebimentos(true);
      if(assinaturaGrupos(receiveState.groups)!==assinaturaExibida){
        fecharModal();
        aviso('O servidor mudou desde a abertura da confirmação. Confira novamente a lista de leitos antes de receber.',true);
        return;
      }
      // Revalida a fila antes de substituir qualquer cópia local.
      const pendentes=queue().filter(x=>x.path==='/api/mapa');
      const setoresPendentes=new Set(pendentes.map(x=>String(x.body&&x.body.setor||'')));
      const aplicaveis=grupos.filter(g=>!g.bloqueado&&!setoresPendentes.has(String(g.id))&&(g.mudancas.length||g.semComparacao));
      if(!aplicaveis.length){
        const msg=$id('sync-modal-msg');if(msg)msg.textContent='As alterações locais pendentes impedem o recebimento seguro. Envie primeiro.';
        return;
      }
      fecharModal();busy=true;atualizarPainel();
      try{
        let recebidos=0;
        for(const grupo of aplicaveis){
          const salvar=NLOffline.receberMapa;
          const sucesso=salvar?salvar(grupo.id,S.data||S.hoje,grupo.remoto):NLOffline.set('GET:'+grupo.url,JSON.stringify(grupo.remoto));
          if(!sucesso)throw new Error('Não foi possível salvar a atualização do setor '+grupo.nome+' neste aparelho.');
          recebidos+=(grupo.semComparacao?(grupo.remoto.linhas||[]).length:(grupo.mudancas||[]).length);
        }
        if(S.aba==='mapa')await ir('mapa');
        await verificarRecebimentos(true);
        aviso('Recebimento concluído: '+recebidos+' leito(s) atualizados em '+aplicaveis.length+' setor(es).',false);
      }catch(e){aviso(e.message||'Não foi possível concluir o recebimento.',true);}
      finally{busy=false;atualizarPainel();verificarRecebimentos(true).catch(()=>{});}
    };
  }

  function iniciar(){
    const panel=$id('sync-copa');
    if(!panel)return;
    panel.hidden=!isCopa();
    if(!isCopa()){
      if(checkTimer){clearInterval(checkTimer);checkTimer=null;}
      atualizarPainel();
      return;
    }
    atualizarPainel();
    verificarRecebimentos(true).catch(()=>{});
    setTimeout(()=>verificarRecebimentos(true).catch(()=>{}),2000);
    if(checkTimer)clearInterval(checkTimer);
    checkTimer=setInterval(()=>{
      atualizarPainel();
      verificarRecebimentos(false).catch(()=>{});
    },30000);
  }

  window.sincronizarEnviarAgora=enviarAgora;
  window.sincronizarReceberAgora=receberAgora;

  const abrirOriginal=window.abrir;
  if(typeof abrirOriginal==='function'){
    window.abrir=async function(){
      const resultado=await abrirOriginal.apply(this,arguments);
      iniciar();
      return resultado;
    };
  }
  const conexaoOriginal=window.atualizarConexao;
  if(typeof conexaoOriginal==='function'){
    window.atualizarConexao=async function(){
      const resultado=await conexaoOriginal.apply(this,arguments);
      if(isCopa()){
        atualizarPainel();
        verificarRecebimentos(false).catch(()=>{});
      }
      return resultado;
    };
  }
  window.addEventListener('nl:sync-queue-changed',atualizarPainel);
  document.addEventListener('visibilitychange',()=>{
    if(!document.hidden&&isCopa())verificarRecebimentos(true).catch(()=>{});
  });
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',iniciar);
  else setTimeout(iniciar,0);
})();
