// A data que ele escrevia à mão à cabeça de cada dia numa nota ("27 outubro",
// "16 novembro"): a primeira vez que começa uma linha nova num dia, a app põe-a
// lá, com a hora em pequeno (algarismos elevados, para viver em texto simples e
// aparecer igual em qualquer sítio onde a nota se leia).

const MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho',
  'agosto', 'setembro', 'outubro', 'novembro', 'dezembro'];
// As formas que já estão nas notas dele: "19 may 26", "29 maio 26", "27 de julho".
const ABREV_EN = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];
const ELEVADOS = '⁰¹²³⁴⁵⁶⁷⁸⁹';

const elevado = (s: string) => s.replace(/\d/g, d => ELEVADOS[Number(d)]);
const doisDigitos = (n: number) => String(n).padStart(2, '0');

export const hojeISO = (agora = new Date()) =>
  `${agora.getFullYear()}-${doisDigitos(agora.getMonth() + 1)}-${doisDigitos(agora.getDate())}`;

/** "16 novembro ¹⁴ʰ³²" */
export function cabecalhoDoDia(agora = new Date()): string {
  const hora = `${elevado(doisDigitos(agora.getHours()))}ʰ${elevado(doisDigitos(agora.getMinutes()))}`;
  return `${agora.getDate()} ${MESES[agora.getMonth()]} ${hora}`;
}

/** Se o dia de hoje já tem cabeçalho na nota — escrito pela app ou à mão. */
export function jaTemHoje(texto: string, agora = new Date()): boolean {
  const m = agora.getMonth();
  const nomes = [MESES[m], MESES[m].slice(0, 3), ABREV_EN[m]]
    .map(n => n.normalize('NFD').replace(/[̀-ͯ]/g, ''));
  const re = new RegExp(`^\\s*0?${agora.getDate()}\\s+(de\\s+)?(${nomes.join('|')})[a-z]*\\b`, 'im');
  return re.test(texto.normalize('NFD').replace(/[̀-ͯ]/g, ''));
}

const chave = (notaId: number) => `notaDatada:${notaId}`;

/** Uma vez por dia e por nota: se ele apagar o cabeçalho, não volta a aparecer. */
export function precisaDeData(notaId: number, texto: string, agora = new Date()): boolean {
  try { if (localStorage.getItem(chave(notaId)) === hojeISO(agora)) return false; } catch { /* sem storage */ }
  return !jaTemHoje(texto, agora);
}

export function marcaDatada(notaId: number, agora = new Date()) {
  try { localStorage.setItem(chave(notaId), hojeISO(agora)); } catch { /* sem storage */ }
}

/** O que vai antes do cabeçalho: uma linha em branco a separá-lo do dia anterior,
 *  a não ser que já lá esteja ou que a nota esteja vazia até aqui. */
export function separador(antes: string): string {
  if (!antes.trim()) return '';
  if (antes.endsWith('\n\n')) return '';
  return antes.endsWith('\n') ? '\n' : '\n\n';
}

/** Numa área de texto: `anterior` → `novo` com o cursor em `cursor`. Se a
 *  alteração foi começar a escrever numa linha vazia e o dia ainda não tem data,
 *  devolve o texto com o cabeçalho e onde fica o cursor; senão, null. */
export function comDataSeFaltar(notaId: number, anterior: string, novo: string, cursor: number,
                                agora = new Date()): { texto: string; cursor: number } | null {
  const inserido = novo.length - anterior.length;
  if (inserido <= 0 || !precisaDeData(notaId, anterior, agora)) return null;
  const ini = novo.lastIndexOf('\n', cursor - 1) + 1;
  const fimRaw = novo.indexOf('\n', cursor);
  const fim = fimRaw === -1 ? novo.length : fimRaw;
  const linha = novo.slice(ini, fim);
  // A linha tem de ser só o que acabou de ser escrito, e não só espaços.
  if (fim - ini !== inserido || linha.includes('\n') || !linha.trim()) return null;
  const antes = novo.slice(0, ini);
  const pre = separador(antes) + cabecalhoDoDia(agora) + '\n';
  marcaDatada(notaId, agora);
  return { texto: antes + pre + novo.slice(ini), cursor: cursor + pre.length };
}
