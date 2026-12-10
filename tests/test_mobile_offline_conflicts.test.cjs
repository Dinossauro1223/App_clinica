'use strict';
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');
const assert = require('node:assert/strict');

const html = fs.readFileSync('mobile/static/index.html', 'utf8');
const match = html.match(/\/\/ BEGIN OFFLINE MAP CONFLICT HELPERS[\s\S]*?\/\/ END OFFLINE MAP CONFLICT HELPERS/);
assert.ok(match, 'helpers de conflito offline devem estar presentes no app');
const helpers = vm.runInNewContext(match[0] +
  '\n;({idsMapa,baseCompletaMapa,contarConflitosMapa,diferencasMapa,assinaturaCompletaMapa,idsParaArquivarOffline})');
const snap = row => JSON.stringify({id_leito: row.id_leito, nome: row.nome || ''});
const base = {
  '1': {id_leito: 1, nome: 'Ana'},
  '2': {id_leito: 2, nome: 'Bia'},
  '3': {id_leito: 3, nome: ''},
};

test('alteração concorrente em leito existente é detectada', () => {
  const atual = [base['1'], {...base['2'], nome: 'Beatriz'}, base['3']];
  assert.equal(helpers.contarConflitosMapa(base, atual, snap), 1);
});
test('inclusão concorrente de leito é detectada', () => {
  const atual = [...Object.values(base), {id_leito: 4, nome: 'Caio'}];
  assert.equal(helpers.contarConflitosMapa(base, atual, snap), 1);
});
test('remoção concorrente de leito é detectada', () => {
  const atual = [base['1'], base['3']];
  assert.equal(helpers.contarConflitosMapa(base, atual, snap), 1);
});
test('mudanças combinadas contam inclusão, remoção e alteração sem duplicar leito ausente', () => {
  const atual = [{...base['1'], nome: 'Ana Maria'}, {id_leito: 4, nome: 'Caio'}];
  assert.equal(helpers.contarConflitosMapa(base, atual, snap), 4);
});
test('base offline incompleta nunca autoriza envio automático', () => {
  assert.equal(helpers.baseCompletaMapa({linhas: [base['1'], base['2']]}, base), false);
  assert.equal(helpers.baseCompletaMapa({linhas: Object.values(base)}, null), false);
  assert.equal(helpers.baseCompletaMapa({linhas: Object.values(base)}, base), true);
});
 
test('base incompleta arquiva todos os leitos locais e remotos, não apenas diferenças conhecidas', () => {
  const baseParcial = {'1': {id_leito: 1, nome: 'Ana'}};
  const local = [
    {id_leito: 1, nome: 'Ana local'},
    {id_leito: 2, nome: 'Bia local'},
  ];
  const servidor = [
    {id_leito: 1, nome: 'Ana servidor'},
    {id_leito: 3, nome: 'Caio servidor'},
  ];
  const ids = helpers.idsParaArquivarOffline(
    baseParcial, local, servidor, false, helpers.assinaturaCompletaMapa
  );
  assert.deepEqual(Array.from(ids).sort(), ['1', '2', '3']);
});

test('base completa arquiva apenas os leitos com alterações locais ou remotas', () => {
  const baseCompleta = {
    '1': {id_leito: 1, nome: 'Ana'},
    '2': {id_leito: 2, nome: 'Bia'},
  };
  const local = [
    {id_leito: 1, nome: 'Ana local'},
    {id_leito: 2, nome: 'Bia'},
  ];
  const servidor = [
    {id_leito: 1, nome: 'Ana'},
    {id_leito: 2, nome: 'Bia servidor'},
  ];
  const ids = helpers.idsParaArquivarOffline(
    baseCompleta, local, servidor, true, helpers.assinaturaCompletaMapa
  );
  assert.deepEqual(Array.from(ids).sort(), ['1', '2']);
});



test('diferenças de mapa identificam leito novo, alterado e removido', () => {
  const antes = [
    {id_leito: 1, codigo: 'CM01', nome: 'Ana', dieta: 'Geral'},
    {id_leito: 2, codigo: 'CM02', nome: 'Bia', dieta: 'Pastosa'},
    {id_leito: 3, codigo: 'CM03', nome: ''}
  ];
  const depois = [
    {id_leito: 1, codigo: 'CM01', nome: 'Ana', dieta: 'Branda'},
    {id_leito: 3, codigo: 'CM03', nome: ''},
    {id_leito: 4, codigo: 'CM04', nome: 'Caio', dieta: 'Geral'}
  ];
  const diff = helpers.diferencasMapa(antes, depois, row => JSON.stringify({
    nome: row.nome || '', dieta: row.dieta || ''
  }));
  assert.deepEqual(
    Array.from(diff, x => [x.codigo, x.tipo]).sort(),
    [['CM01', 'alterado'], ['CM02', 'removido'], ['CM04', 'novo']]
  );
});

test('comparação completa inclui dados clínicos aninhados e ignora metadados de sincronização', () => {
  const base = {
    id_leito: 16, codigo: 'CM16', nome: 'Paciente',
    visita: {peso_kg: 60, altura_cm: 165},
    atualizado_em: '2026-12-06T08:00:00-03:00', data_base: '2026-12-06'
  };
  const somenteMetadados = {
    ...base, atualizado_em: '2026-12-06T09:00:00-03:00', data_base: '2026-12-05'
  };
  const dadoAlterado = {
    ...base, visita: {peso_kg: 61, altura_cm: 165}
  };
  assert.equal(helpers.assinaturaCompletaMapa(base), helpers.assinaturaCompletaMapa(somenteMetadados));
  assert.notEqual(helpers.assinaturaCompletaMapa(base), helpers.assinaturaCompletaMapa(dadoAlterado));
});

test('interface apresenta os dois comandos globais e carrega controlador da Copa', () => {
  const controller = fs.readFileSync('mobile/static/sincronizacao_copa.js', 'utf8');
  assert.doesNotThrow(() => new vm.Script(controller, {filename: 'sincronizacao_copa.js'}));
  assert.match(html, /id=sync-enviar/);
  assert.match(html, /id=sync-receber/);
  assert.match(html, /sincronizacao_copa\.js/);
  assert.match(controller, /window\.sincronizarEnviarAgora/);
  assert.match(controller, /window\.sincronizarReceberAgora/);
  assert.match(controller, /Confirmar envio para todos os setores/);
  assert.match(controller, /Confirmar recebimento das atualizações/);
  assert.match(controller, /Há alterações locais deste setor ainda não enviadas/);
});

test('a Copa não envia a fila automaticamente e mantém alterações de mapa locais até confirmação', () => {
  assert.match(html, /if\(perfilCache\(\)==='copa'\)return/);
  assert.match(html, /A Copa mantém o envio do mapa sob confirmação global/);
  assert.match(html, /\/api\/refeicoes\/status/);
  assert.match(html, /salvo_localmente:true/);
  assert.match(html, /Use “Enviar atualizações” para encaminhar todos os setores/);
});

test('GET da API usa cache no-store para receber imediatamente mapas publicados no computador', () => {
  assert.match(html, /const getInit=\{\.\.\.init,cache:'no-store'/);
  assert.match(html, /'Cache-Control':'no-cache'/);
});

test('botões do mobile têm animação de clique e vibração curta', () => {
  assert.match(html, /\.btn\.nutrilab-click\{/);
  assert.match(html, /navigator\.vibrate\(18\)/);
  assert.match(html, /pointerdown/);
});


test('envio offline é bloqueado quando não existe comparação completa com o servidor', () => {
  assert.match(html, /if\(nConflitos===null\|\|nConflitos<0\)return/);
  assert.match(html, /Envio bloqueado até existir uma comparação completa e atual do servidor/);
  const controller = fs.readFileSync('mobile/static/sincronizacao_copa.js', 'utf8');
  assert.match(controller, /const bloqueadoConferencia=conflitos===null\|\|conflitos<0/);
  assert.match(controller, /!S\.servidorOnline\|\|bloqueadoConferencia\?'disabled'/);
});

test('divergências mostram campos alterados e preservam snapshots local/remoto antes da resolução', () => {
  assert.match(html, /function camposAlteradosOffline/);
  assert.match(html, /<b>Neste aparelho<\/b>/);
  assert.match(html, /<b>Servidor<\/b>/);
  assert.match(html, /<b>Base<\/b>/);
  assert.match(html, /function arquivarConflitosOffline/);
  assert.match(html, /nConflitos!==0\?divergenciasOfflineHtml\(q\)/);
  assert.match(html, /function valorCampoOffline/);
  assert.match(html, /<b>Base<\/b>/);
  assert.match(html, /<b>Neste aparelho<\/b>/);
  assert.match(html, /<b>Servidor<\/b>/);
  assert.match(html, /local:selecionar\(item\.body\.linhas\)/);
  assert.match(html, /servidor:selecionar\(item\.versaoServidorComparacao\)/);
  assert.match(html, /As versões local e remota serão preservadas/);
  assert.match(html, /if\(nConflitos===null\)\{\s*botaoReverter\.disabled=true/);
  assert.match(html, /if\(nConflitos===null\)return/);
  assert.match(html, /if\(nConflitos>0\|\|nConflitos<0\)arquivarConflitosOffline/);
  assert.match(html, /function idsParaArquivarOffline/);
  assert.match(html, /base_completa:baseCompleta/);
  assert.match(html, /mapas\.some\(x=>!Array\.isArray\(x\.versaoServidorComparacao\)\)/);
  assert.match(html, /if\(!remoto\|\|!Array\.isArray\(remoto\.linhas\)\)return null/);
  const inicioConflitos = html.indexOf('async function conflitos(q)');
  const snapshotRemoto = html.indexOf('const linhas=cache[key].linhas||[]', inicioConflitos);
  const validaBase = html.indexOf('if(!item.baseCompleta||!item.base', inicioConflitos);
  assert.ok(snapshotRemoto >= 0 && validaBase > snapshotRemoto,
    'o snapshot remoto deve ser obtido antes de bloquear por base incompleta');
  assert.match(html, /catch\(e\)\{msg\.textContent=e\.message\|\|'Não foi possível arquivar as versões/);
  assert.match(html, /detalhesConflitos:\(\)=>divergenciasOfflineHtml\(queue\(\)\)/);
  const controller = fs.readFileSync('mobile/static/sincronizacao_copa.js', 'utf8');
  assert.match(controller, /NLOffline\.arquivarConflitos\('copa_confirmou_envio_local'\)/);
  assert.match(controller, /NLOffline\.detalhesConflitos\(\)/);
  assert.match(controller, /conflitos!==0&&conflitos!==null&&NLOffline\.detalhesConflitos/);
});

test('primeiro recebimento oferece o snapshot completo do servidor em vez de apenas inicializar a base local', () => {
  const controller = fs.readFileSync('mobile/static/sincronizacao_copa.js', 'utf8');
  assert.match(controller, /Primeiro acesso ou instalação sem snapshot: oferecer o mapa remoto/);
  assert.match(controller, /tipo:'sem_base'/);
  assert.match(controller, /g\.semComparacao\?\(g\.remoto\.linhas\|\|\[\]\)\.length/);
  assert.match(controller, /!elegiveis\.length\?'disabled'/);
  assert.match(controller, /Receber mapa completo/);
  assert.doesNotMatch(controller, /const gravouBase=NLOffline\.set\('GET:'\+url/);
});
