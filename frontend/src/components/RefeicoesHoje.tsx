import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Check, Utensils } from 'lucide-react';
import { mealsApi, MealDay } from '../api';

// O mesmo código de cores da página da Alimentação, só no ponto à direita: o
// cartão vive ao lado dos hábitos e tem de ter o feitio deles.
const PONTO: Record<string, { cor: string; texto: string }> = {
  feito: { cor: 'bg-emerald-400', texto: 'a horas' },
  fora: { cor: 'bg-amber-400', texto: 'fora de horas' },
  falhado: { cor: 'bg-rose-400/80', texto: 'falhou' },
  aberto: { cor: 'bg-sky-400', texto: 'a decorrer' },
  por_vir: { cor: 'bg-white/20', texto: 'por vir' },
};

const ICONE: Record<string, string> = { breakfast: '🥐', lunch: '🍽️', dinner: '🌙' };
const ICONE_SUP = '💊';

const horaDe = (iso: string) =>
  new Date(iso).toLocaleTimeString('pt-PT', { hour: '2-digit', minute: '2-digit' });

/** As refeições e os suplementos de hoje, a um toque como os hábitos. O que se
 *  comeu escreve-se na página da Alimentação; aqui é só dizer "comi". */
export default function RefeicoesHoje() {
  const navigate = useNavigate();
  const [dia, setDia] = useState<MealDay | null>(null);
  const [aEditar, setAEditar] = useState<string | null>(null);
  const cancelar = useRef(false);

  const carregar = () => mealsApi.day().then(setDia).catch(() => setDia(null));
  useEffect(() => { carregar(); }, []);

  if (!dia || (dia.slots.length === 0 && dia.supplements.length === 0)) return null;

  const feitas = dia.slots.filter(s => s.log).length + dia.supplements.filter(s => s.taken_at).length;
  const total = dia.slots.length + dia.supplements.length;

  const hojeISO = dia.date;
  const agoraHHMM = () => new Date().toTimeString().slice(0, 5);

  // Uma linha só por coisa, com a hora à direita: com uma segunda linha de
  // detalhe a coluna deixava de caber num portátil. Carregar na hora edita-a
  // ali mesmo — num feito muda a hora a que foi; num por fazer marca-o a essa
  // hora (o almoço das 13h que só se marcou às 17h).
  const linha = ({ chave, feito, icone, nome, hora, legenda, ponto, titulo, aoCarregar, aoMudarHora, className = 'flex' }: {
    chave: string; feito: boolean; icone: string; nome: string; hora: string | null; legenda: string;
    ponto?: { cor: string; texto: string }; titulo: string;
    aoCarregar: () => void; aoMudarHora: (hhmm: string) => Promise<void>; className?: string;
  }) => (
    <div key={chave} onClick={aoCarregar} title={titulo}
      className={`${className} items-center gap-3 px-3 py-1.5 [@media(max-height:780px)]:py-1 lg:flex-1 cursor-pointer hover:bg-white/5 transition`}>
      <div className={`w-5 h-5 rounded-full border-2 flex items-center justify-center shrink-0 ${
        feito ? 'border-green-400 bg-green-400' : 'border-gray-600'
      }`}>
        {feito && <Check size={12} className="text-black" />}
      </div>
      <span className="text-sm">{icone}</span>
      <div className="flex-1 min-w-0">
        <p className={`text-sm font-medium truncate ${feito ? 'line-through text-gray-600' : ''}`}>{nome}</p>
      </div>
      <span className="text-[10px] text-gray-600 tabular-nums shrink-0 flex items-center gap-1.5"
        onClick={e => e.stopPropagation()}>
        {aEditar === chave ? (
          <input type="time" autoFocus defaultValue={hora || agoraHHMM()}
            onKeyDown={e => {
              if (e.key === 'Enter') (e.target as HTMLInputElement).blur();
              if (e.key === 'Escape') { cancelar.current = true; (e.target as HTMLInputElement).blur(); }
            }}
            onBlur={async e => {
              const v = e.target.value;
              const desistiu = cancelar.current;
              cancelar.current = false;
              setAEditar(null);
              if (!desistiu && v && v !== hora) { await aoMudarHora(v).catch(() => {}); carregar(); }
            }}
            className="w-[74px] bg-[#222] border border-[#333] rounded px-1 py-0.5 text-[11px] text-gray-200 focus:outline-none focus:border-blue-500" />
        ) : (
          <button onClick={() => setAEditar(chave)}
            title={feito ? 'Mudar a hora' : 'Marcar a uma hora à escolha'}
            className="px-1 py-0.5 rounded hover:bg-white/10 hover:text-gray-300">
            {feito && hora ? `✓ ${hora}` : legenda}
          </button>
        )}
        {ponto && <span className={`w-1.5 h-1.5 rounded-full ${ponto.cor}`} title={ponto.texto} />}
      </span>
    </div>
  );

  return (
    <div className="bg-[#161616] rounded-2xl border border-[#222] overflow-hidden lg:grow lg:shrink-0 lg:flex lg:flex-col">
      <div className="flex items-center justify-between px-4 py-2.5 border-b border-[#222] shrink-0">
        <button onClick={() => navigate('/meals')}
          className="text-sm font-medium text-gray-300 hover:text-white flex items-center gap-2">
          <Utensils size={14} className="text-orange-400" /> Refeições de Hoje
        </button>
        <div className="flex items-center gap-1.5">
          {/* Em ecrãs baixos os suplementos não têm linha própria: ficam aqui,
              a um toque, para a coluna caber sem rolar. */}
          {dia.supplements.map(sup => (
            <button key={sup.id}
              onClick={async () => { await mealsApi.takeSupplement(sup.id, !sup.taken_at).catch(() => {}); carregar(); }}
              title={sup.taken_at ? `${sup.name}: tomado às ${horaDe(sup.taken_at)} — carrega para desmarcar` : `${sup.name}: marcar como tomado`}
              className={`[@media(min-height:860px)]:hidden text-[10px] px-2 py-0.5 rounded-full border transition-colors ${
                sup.taken_at
                  ? 'bg-green-400/10 border-green-400/30 text-green-300'
                  : 'border-[#333] text-gray-500 hover:text-gray-300'
              }`}>
              {sup.taken_at ? '✓ ' : ''}{sup.name}
            </button>
          ))}
          <span className="text-xs text-gray-500 ml-1">{feitas}/{total}</span>
        </div>
      </div>
      <div className="divide-y divide-[#1a1a1a] lg:flex-1 lg:flex lg:flex-col">
        {dia.slots.map(s => {
          const ponto = PONTO[s.state] || PONTO.por_vir;
          return linha({
            chave: `m-${s.key}`,
            feito: !!s.log,
            icone: ICONE[s.key] || '🍴',
            nome: s.name,
            hora: s.log ? horaDe(s.log.eaten_at) : null,
            legenda: `${s.start_time}–${s.end_time}`,
            ponto,
            titulo: s.log
              ? `${ponto.texto}${s.log.description ? ` · ${s.log.description}` : ''} — carrega para desmarcar`
              : `${s.start_time}–${s.end_time} · ${ponto.texto} — carrega para marcar como comida agora`,
            aoCarregar: async () => {
              if (s.log) await mealsApi.deleteLog(s.log.id).catch(() => {});
              else await mealsApi.log({ slot_key: s.key }).catch(() => {});
              carregar();
            },
            aoMudarHora: async hhmm => {
              const eaten_at = `${hojeISO}T${hhmm}:00`;
              if (s.log) await mealsApi.updateLog(s.log.id, { eaten_at });
              else await mealsApi.log({ slot_key: s.key, eaten_at, date: hojeISO });
            },
          });
        })}
        {dia.supplements.map(sup => linha({
          chave: `s-${sup.id}`,
          feito: !!sup.taken_at,
          icone: ICONE_SUP,
          nome: sup.name,
          hora: sup.taken_at ? horaDe(sup.taken_at) : null,
          legenda: sup.time_hint ? `⏰ ${sup.time_hint}` : sup.dose || '—',
          titulo: sup.taken_at ? 'Carrega para desmarcar' : 'Marcar como tomado',
          className: 'hidden [@media(min-height:860px)]:flex',
          aoCarregar: async () => { await mealsApi.takeSupplement(sup.id, !sup.taken_at).catch(() => {}); carregar(); },
          aoMudarHora: async hhmm => { await mealsApi.takeSupplement(sup.id, true, hojeISO, hhmm); },
        }))}
      </div>
    </div>
  );
}
