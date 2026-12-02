"""Militares de uma escala: cadastrar, incluir, reordenar a antiguidade, retirar da escala e excluir do cadastro."""
from datetime import date

import pandas as pd
import streamlit as st

from sisescala import cadastro as cd
from sisescala import gestao
from sisescala import ui
from sisescala.componente import ordem_interativa
from sisescala.modelos import ROTULO_IMPEDIMENTO, Militar, formatar_nip, rotulo_militar
from sisescala.sessao import agir, pagina

P = pagina()
ctx, uid = P.ctx, P.uid
admin = P.user.admin

ed_ids = [e.id for e in P.editaveis()]
ui.cabecalho("Militares", "Quem faz parte de cada escala, a ordem de antiguidade nela e os dados de cadastro.", "users")
if not ed_ids:
    ui.vazio("Você ainda não tem escala", "Crie uma escala em Gerenciar escalas (ou importe uma planilha) para cadastrar militares nela.", "users")
    st.stop()

esc_id = st.selectbox("Escala", ed_ids, format_func=lambda i: ctx.escala(i).nome, key="mil_escala")
esc = ctx.escala(esc_id)
ctx.numerar_escala(esc)
membros = [ctx.militar(i) for i in ctx.integrantes(esc)]          # quem saiu fica só no histórico (abaixo)
ex_membros = ctx.ex_integrantes(esc)
st.caption(f"{len(membros)} militar(es) em {esc.nome}. A antiguidade vale só dentro desta escala: 1 é o mais antigo, "
           "o último é o mais moderno.")


def _de_outras_escalas() -> list[str]:
    """Militares já cadastrados que ainda não estão nesta escala (das minhas outras escalas; o administrador vê todos)."""
    aqui = set(ctx.integrantes(esc))
    if admin:
        return [m.id for m in ctx.militares if m.id not in aqui]
    return sorted({p.militar_id for e in P.editaveis() if e.id != esc_id for p in e.membros} - aqui)


@st.dialog("Cadastrar novo militar", width="large")
def dialogo_novo():
    st.caption(f"O militar é cadastrado e já entra na escala {esc.nome}.")
    a, b, c = st.columns(3)
    nm, pt, esp = a.text_input("Nome de guerra"), b.text_input("Posto/Graduação", placeholder="Ex.: 2ºSG"), c.text_input("Especialidade", placeholder="Ex.: PL")
    a, b, c = st.columns(3)
    nip = a.text_input("NIP", placeholder="Ex.: 11.0316.11")
    om = b.text_input("OM (sigla/código)")
    a, b, c = st.columns(3)
    pos = a.number_input("Posição na antiguidade", 0, len(membros) + 1, 0,
                         help="1 = o mais antigo da escala. Deixe 0 para entrar no fim da fila (o mais moderno).")
    em = b.text_input("E-mail")
    a, b = st.columns(2)
    ra, ce = a.text_input("Ramal"), b.text_input("Celular")
    if nm.strip():
        st.caption("Vai aparecer assim na escala: **" + rotulo_militar(Militar("x", nm.strip(), pt.strip(), 0, nip.strip(),
                   especialidade=esp.strip())) + "**")
    st.caption("Só o nome é obrigatório. Posição: 1 = mais antigo · 0 = no fim (mais moderno).")
    if st.button("Cadastrar e incluir na escala", type="primary", use_container_width=True):
        def _novo():
            m = cd.adicionar_militar(ctx, nm, pt, nip, om, None, em, ra, ce, esp)
            gestao.adicionar_militares(ctx, uid, esc_id, [m.id], date.today(), pos or None)
        agir(_novo, "Militar cadastrado e incluído na escala.")


@st.dialog("Incluir militar já cadastrado", width="large")
def dialogo_incluir():
    livres = _de_outras_escalas()
    if not livres:
        st.info("Não há outros militares cadastrados para incluir. Use **Cadastrar novo militar** ou importe uma planilha.")
        return
    st.caption(f"Escolha quem já está cadastrado (em outra escala sua) e quer entrar também em {esc.nome}.")
    nomes = {m.id: m.rotulo for m in ctx.militares}
    sel = st.multiselect("Militares", livres, format_func=nomes.get)
    hoje = date.today()
    obices = [f"**{ctx.militar(i.militar_id).nome}**: {ROTULO_IMPEDIMENTO.get(i.tipo, i.tipo)} de {i.inicio:%d/%m/%Y}"
              + (f" a {i.fim:%d/%m/%Y}" if i.fim else " (sem data final)")
              for i in ctx.impedimentos if i.militar_id in sel and (i.fim is None or i.fim >= hoje)]
    if obices:
        st.info("Esses militares já têm impedimentos lançados. Eles **valem sozinhos nesta escala** (ninguém de férias, "
                "curso ou dispensado é escalado nem entra na fila nesses dias):\n\n" + "\n\n".join(f"- {o}" for o in obices))
    a, b = st.columns(2)
    desde = a.date_input("Entra na escala em", date.today(), format="DD/MM/YYYY")
    pos = b.number_input("Posição na antiguidade", 0, len(membros) + len(sel) + 1, 0,
                         help="1 = o mais antigo da escala. Deixe 0 para entrar no fim da fila (o mais moderno).")
    if sel and st.button("Incluir na escala", type="primary", use_container_width=True):
        agir(lambda: gestao.adicionar_militares(ctx, uid, esc_id, sel, desde, pos or None), "Militares incluídos na escala.")


b1, b2, _ = st.columns([1.3, 1.6, 3])
if b1.button("Cadastrar novo", type="primary", icon=":material/person_add:"):
    dialogo_novo()
if b2.button("Incluir já cadastrado", icon=":material/group_add:"):
    dialogo_incluir()

if not membros:
    ui.vazio("Nenhum militar nesta escala", "Use Cadastrar novo, Incluir já cadastrado ou importe uma planilha.", "users")
    st.stop()

if len(membros) > 1:
    with st.expander("Mudar a antiguidade (arraste os nomes)", expanded=True, icon=":material/swap_vert:"):
        nova = ordem_interativa([{"id": m.id, "nome": rotulo_militar(m, com_nip=False),
                                  "posto": f"({formatar_nip(m.nip)})" if m.nip else ""} for m in membros], key=f"ord_{esc_id}")
        if nova:
            agir(lambda: gestao.definir_ordem_da_escala(ctx, uid, esc_id, nova), "Antiguidade atualizada.")

busca = st.text_input("Buscar", placeholder="Nome, posto, NIP ou OM", label_visibility="collapsed", key="mil_busca")
linhas = [{"Marcar": False, "id": m.id, "Nº": cd.posicao_na_escala(ctx, esc, m.id), "Nome de guerra": m.nome, "Posto/Grad.": m.posto, "Espec.": m.especialidade,
           "NIP": m.nip, "OM": m.om, "E-mail": m.email, "Ramal": m.ramal, "Celular": m.celular}
          for m in membros if not busca or busca.lower() in f"{m.nome} {m.posto} {m.especialidade} {m.nip} {m.om}".lower()]
with st.container(border=True):
    ed = st.data_editor(pd.DataFrame(linhas), hide_index=True, width="stretch", disabled=["id", "Nº"], key="mil_editor",
                        column_config={"id": None, "Marcar": st.column_config.CheckboxColumn(width="small"),
                                       "Nº": st.column_config.NumberColumn("Antiguidade", width="small")})
    marcados = list(ed.loc[ed["Marcar"], "id"])
    c1, c2, c3, _ = st.columns([1.2, 1.4, 1.5, 1])
    if c1.button("Salvar dados", type="primary", icon=":material/save:"):
        def _salvar():
            for _, r in ed.iterrows():
                cd.editar_militar(ctx, r["id"], nome=r["Nome de guerra"], posto=r["Posto/Grad."] or "", especialidade=r["Espec."] or "", nip=r["NIP"] or "",
                                  om=r["OM"] or "", email=r["E-mail"] or "", ramal=r["Ramal"] or "", celular=r["Celular"] or "")
        agir(_salvar, "Cadastro atualizado.")
    with c2.popover("Retirar da escala", icon=":material/person_remove:"):
        st.caption("Tira o militar só desta escala (saiu da OM, mudou de escala...). Ele continua cadastrado e em outras "
                   "escalas. **Os serviços que ele já deu ficam como estão**: só deixa de concorrer da data em diante.")
        como = st.radio("Quando", ["hoje", "data", "apagar"], key="ret_como",
                        format_func={"hoje": "A partir de hoje",
                                     "data": "A partir de uma data (primeiro dia fora da escala)",
                                     "apagar": "Apagar de vez: cadastro feito por engano (refaz a escala, inclusive o passado)"}.get)
        quando = st.date_input("Primeiro dia fora da escala", date.today(), format="DD/MM/YYYY",
                               key="ret_data") if como == "data" else None
        if como == "apagar":
            st.warning("A escala será recalculada como se o militar **nunca** tivesse estado nela: serviços passados "
                       "mudam de dono. Use só para corrigir cadastro feito por engano.")
        st.write(f"{len(marcados)} militar(es) marcado(s).")
        if marcados and st.button("Confirmar retirada", key="ret_ok", type="primary"):
            agir(lambda: gestao.remover_militares(ctx, uid, esc_id, marcados, quando, apagar=como == "apagar"),
                 "Militares retirados da escala." if como != "apagar" else "Militares apagados da escala.")
    c3.caption("Para tirar alguém da escala use **Retirar da escala**: ele continua cadastrado e vinculado.")

if ex_membros:
    with st.expander(f"Saíram da escala ({len(ex_membros)})", icon=":material/history:"):
        st.caption("Ficam guardados só para o histórico: os serviços que deram continuam na prévia e no detalhe dos dias "
                   "passados. Não concorrem mais. Para voltar com alguém, use **Incluir já cadastrado**.")
        st.dataframe(pd.DataFrame([{"Militar": ctx.militar(i).rotulo,
                                    "Último dia na escala": (f"{ctx.saida(esc, i):%d/%m/%Y}" if ctx.saida(esc, i) else "—")}
                                   for i in ex_membros]), hide_index=True, width="stretch")
        sel_ex = st.multiselect("Apagar de vez (cadastro por engano: refaz o passado)", ex_membros,
                                format_func=lambda i: ctx.militar(i).rotulo, key="ex_apagar")
        if sel_ex and st.button("Apagar de vez do histórico desta escala", key="ex_ok"):
            agir(lambda: gestao.remover_militares(ctx, uid, esc_id, sel_ex, apagar=True), "Apagados do histórico da escala.")

if admin:
    sem_escala = [m for m in ctx.militares if not any(m.id in ctx.integrantes(e) for e in ctx.escalas)]
    with st.expander(f"Administração: militares fora de qualquer escala ({len(sem_escala)})"):
        st.caption("Cadastros soltos (ninguém os escala). Só dá para excluir quem não está em escala, não tem conta "
                   "vinculada e não tem papeleta.")
        if not sem_escala:
            st.write("Nenhum.")
        else:
            nomes_solto = {m.id: m.rotulo for m in sem_escala}
            sel = st.multiselect("Militares para excluir do cadastro", list(nomes_solto), format_func=nomes_solto.get)
            if sel:
                st.warning(f"{len(sel)} militar(es) serão apagados do cadastro do sistema, com impedimentos e lançamentos deles. "
                           "**Tem certeza?**")
                if st.button("Sim, excluir do cadastro", key="mil_del"):
                    agir(lambda: cd.excluir_militares(ctx, sel, uid), "Militares excluídos do cadastro.")
