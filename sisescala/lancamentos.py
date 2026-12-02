"""Lançamentos que mudam a escala: impedimentos e dispensas, dispensa no dia do serviço, troca forçada, dias especiais,
guarnecimento e eventos.

Quem lança: o detalhista e o auxiliar dele. O auxiliar lança só nas escalas em que é auxiliar e só para os
militares dessas escalas. Ninguém lança (nem remove) dispensa ou impedimento para si mesmo: isso cabe a outro
responsável.
"""
from __future__ import annotations

import uuid
from dataclasses import fields
from datetime import date, datetime

from . import notificacoes as nt
from .modelos import (Contexto, DiaEspecial, Escala, Evento, Guarnecimento, Impedimento, Ocorrencia, PeriodoRoxa,
                      Troca)
from .permissoes import PermissaoNegada, eh_auxiliar, eh_detalhista, pode_decidir

PROPRIO = "ninguém lança dispensa ou impedimento para si mesmo: peça a outro responsável (detalhista ou auxiliar)"


def _meu_militar(ctx: Contexto, usuario_id: str) -> str:
    u = ctx.usuario(usuario_id)
    return u.militar_id if u else ""


def _carimbo(item, usuario_id: str, agora: datetime | None):
    """Registra quem lançou e quando (o que já vem com carimbo, de importação ou dado antigo, não muda)."""
    if not item.criado_por:
        item.criado_por = usuario_id
    if item.criado_em is None:
        item.criado_em = agora or datetime.now()
    return item


def escalas_lancaveis(ctx: Contexto, usuario_id: str) -> list[Escala]:
    """Escalas em que o usuário pode lançar (é o detalhista ou o auxiliar)."""
    return [e for e in ctx.escalas if pode_decidir(ctx, usuario_id, e)]


def militares_lancaveis(ctx: Contexto, usuario_id: str) -> list[str]:
    """Militares para quem o usuário pode lançar impedimentos: os das escalas em que ele é o detalhista ou auxiliar.
    Nunca ele mesmo."""
    u = ctx.usuario(usuario_id)
    if not u or not u.ativo:
        return []
    base = {p.militar_id for e in ctx.escalas if pode_decidir(ctx, usuario_id, e) for p in e.membros}
    nomes = {m.id: m.nome for m in ctx.militares}
    return sorted((m for m in base if m != u.militar_id and m in nomes), key=lambda m: nomes[m])


def _exigir_militar(ctx: Contexto, usuario_id: str, militar_id: str) -> None:
    if militar_id and militar_id == _meu_militar(ctx, usuario_id):
        raise PermissaoNegada(PROPRIO)
    if militar_id not in militares_lancaveis(ctx, usuario_id):
        raise PermissaoNegada("você só lança para militares das escalas em que é detalhista ou auxiliar")


def _exigir_escala(ctx: Contexto, usuario_id: str, escala_id: str) -> Escala:
    esc = ctx.escala(escala_id)
    if not pode_decidir(ctx, usuario_id, esc):
        raise PermissaoNegada("você só lança nas escalas em que é detalhista ou auxiliar")
    return esc


def _exigir_alguma_escala(ctx: Contexto, usuario_id: str) -> None:
    if not escalas_lancaveis(ctx, usuario_id):
        raise PermissaoNegada("somente o detalhista e o auxiliar lançam")


def lancar_impedimento(ctx: Contexto, usuario_id: str, imp: Impedimento, agora: datetime | None = None) -> None:
    _exigir_militar(ctx, usuario_id, imp.militar_id)
    if erros := imp.validar():
        raise ValueError("; ".join(erros))
    ctx.impedimentos.append(_carimbo(imp, usuario_id, agora))


def lancar_dispensa_no_dia(ctx: Contexto, usuario_id: str, oc: Ocorrencia, agora: datetime | None = None) -> None:
    """Dispensa o militar do serviço em que estava escalado: Disp com justificativa, retém avança, devolução."""
    esc = _exigir_escala(ctx, usuario_id, oc.escala_id)
    if oc.militar_id == _meu_militar(ctx, usuario_id):
        raise PermissaoNegada(PROPRIO)
    if not any(p.militar_id == oc.militar_id for p in esc.membros):
        raise ValueError("o militar não faz parte desta escala")
    if erros := oc.validar():
        raise ValueError("; ".join(erros))
    ctx.ocorrencias.append(_carimbo(oc, usuario_id, agora))
    nt.notificar(ctx, nt.usuarios_do_militar(ctx, oc.militar_id), "devolucao",
                 f"Você foi dispensado do serviço de {oc.data:%d/%m/%Y} ({esc.nome}): {oc.motivo}. "
                 f"Você tem um serviço a devolver em até {ctx.janela_devolucao_dias} dias (página Devoluções).", esc.id)


def _eh_admin(ctx: Contexto, usuario_id: str) -> bool:
    u = ctx.usuario(usuario_id)
    return bool(u and u.ativo and u.admin)


def _exigir_dia(ctx: Contexto, usuario_id: str, de: DiaEspecial) -> None:
    """Dia especial vale para UMA escala (detalhista ou auxiliar dela) ou, sem escala, para todas (só o administrador)."""
    if de.escala_id:
        _exigir_escala(ctx, usuario_id, de.escala_id)
    elif not _eh_admin(ctx, usuario_id):
        raise PermissaoNegada("dia especial para todas as escalas só o administrador lança; escolha uma escala sua")


def lancar_dia_especial(ctx: Contexto, usuario_id: str, de: DiaEspecial, agora: datetime | None = None) -> None:
    """Feriado, licença administrativa ou outro dia/período sem expediente. `conta_como` força preta ou vermelha."""
    _exigir_dia(ctx, usuario_id, de)
    if de.tipo not in ("feriado", "sem_expediente"):
        raise ValueError("tipo inválido: use feriado ou sem expediente")
    if de.conta_como not in ("", "preta", "vermelha"):
        raise ValueError("conta como inválido: use automático, preta ou vermelha (roxa é um período roxo)")
    if de.data_fim is not None and de.data_fim < de.data:
        raise ValueError("a data final não pode ser anterior à inicial")
    ctx.dias_especiais.append(_carimbo(de, usuario_id, agora))


def _lista_e_chave(ctx: Contexto, item):
    lista = {DiaEspecial: ctx.dias_especiais, PeriodoRoxa: ctx.roxas, Guarnecimento: ctx.guarnecimentos}[type(item)]
    ignora = {"criado_por", "criado_em", "escala_id", "id"}
    return lista, lambda x: tuple(getattr(x, f.name) for f in fields(x) if f.name not in ignora)


def _em_varias(ctx: Contexto, usuario_id: str, modelo, escala_ids: list[str], lancar, agora) -> list[str]:
    """Lança o mesmo item em várias escalas de uma vez. Tudo ou nada: se uma falhar (permissão ou regra), nenhuma muda.
    Quem já tem item idêntico na escala é pulado. Devolve os nomes das escalas em que realmente lançou."""
    import copy
    ids = [i for i in dict.fromkeys(escala_ids) if i]
    if not ids:
        raise ValueError("escolha pelo menos uma escala")
    lista, chave = _lista_e_chave(ctx, modelo)
    antes = list(lista)
    nomes: list[str] = []
    try:
        for eid in ids:
            esc = ctx.escala(eid)
            if len(ids) > 1 and not eh_detalhista(ctx, usuario_id, esc):
                raise PermissaoNegada(f"para lançar em várias escalas você precisa ser o detalhista de cada uma ({esc.nome})")
            item = copy.copy(modelo)
            item.escala_id = eid
            if any(x.escala_id == eid and chave(x) == chave(item) for x in lista):
                continue
            lancar(ctx, usuario_id, item, agora)
            nomes.append(esc.nome)
    except Exception:
        lista[:] = antes                                  # desfaz tudo
        raise
    return nomes


def lancar_dia_especial_em(ctx: Contexto, usuario_id: str, de: DiaEspecial, escala_ids: list[str],
                           agora: datetime | None = None) -> list[str]:
    """Mesmo feriado/licença/ponto facultativo em várias escalas (só nas que o usuário é detalhista)."""
    return _em_varias(ctx, usuario_id, de, escala_ids, lancar_dia_especial, agora)


def lancar_periodo_roxo_em(ctx: Contexto, usuario_id: str, r: PeriodoRoxa, escala_ids: list[str],
                           agora: datetime | None = None) -> list[str]:
    """Mesmo período roxo em várias escalas (cada uma precisa participar da roxa)."""
    return _em_varias(ctx, usuario_id, r, escala_ids, lancar_periodo_roxo, agora)


def _exigir_roxo(ctx: Contexto, usuario_id: str, r: PeriodoRoxa) -> None:
    """Período roxo é regra da escala: só o detalhista (ou o administrador, para todas as escalas)."""
    if r.escala_id:
        if not eh_detalhista(ctx, usuario_id, ctx.escala(r.escala_id)):
            raise PermissaoNegada("só o detalhista da escala cria ou remove período roxo")
    elif not _eh_admin(ctx, usuario_id):
        raise PermissaoNegada("período roxo para todas as escalas só o administrador lança; escolha uma escala sua")


def lancar_periodo_roxo(ctx: Contexto, usuario_id: str, r: PeriodoRoxa, agora: datetime | None = None) -> None:
    """Período em que o dia conta como roxa para a escala (fila própria, funciona todos os dias)."""
    _exigir_roxo(ctx, usuario_id, r)
    if not r.nome.strip():
        raise ValueError("informe o nome do período roxo")
    if r.fim < r.inicio:
        raise ValueError("a data final não pode ser anterior à inicial")
    if r.escala_id and not ctx.escala(r.escala_id).participa_roxa:
        raise ValueError("esta escala não participa da roxa: ative em Gerenciar escalas → Editar (\"Participa da escala roxa\")")
    if any(o.inicio <= r.fim and r.inicio <= o.fim and (not o.escala_id or not r.escala_id or o.escala_id == r.escala_id)
           for o in ctx.roxas):
        raise ValueError("já existe um período roxo que coincide com essas datas nesta escala")
    if not r.id:
        r.id = f"r{max([int(o.id[1:]) for o in ctx.roxas if o.id[1:].isdigit()] + [0]) + 1}"
    ctx.roxas.append(_carimbo(r, usuario_id, agora))


def lancar_guarnecimento(ctx: Contexto, usuario_id: str, g: Guarnecimento, agora: datetime | None = None) -> None:
    """Decisão do comando para o dia. Uma nova decisão para a mesma escala e dia SUBSTITUI a anterior."""
    _exigir_escala(ctx, usuario_id, g.escala_id)
    ctx.guarnecimentos[:] = [x for x in ctx.guarnecimentos if not (x.escala_id == g.escala_id and x.data == g.data)]
    ctx.guarnecimentos.append(_carimbo(g, usuario_id, agora))


def lancar_guarnecimento_em(ctx: Contexto, usuario_id: str, g: Guarnecimento, escala_ids: list[str],
                            agora: datetime | None = None) -> list[str]:
    """A mesma decisão do comando (guarnece ou não, no dia) em várias escalas (só as que o usuário é detalhista)."""
    return _em_varias(ctx, usuario_id, g, escala_ids, lancar_guarnecimento, agora)


# ------------------------------------------------------------------ troca forçada (sem papeleta)
GRUPO_DEV = "dev"


def _exigir_partes(ctx: Contexto, usuario_id: str, esc: Escala, ids: tuple[str, ...], motivo: str) -> None:
    eu = _meu_militar(ctx, usuario_id)
    if eu and eu in ids:
        raise PermissaoNegada("ninguém lança troca forçada envolvendo a si mesmo: peça a outro responsável")
    if not motivo.strip():
        raise ValueError("informe o motivo da troca forçada")
    pendentes = {m for q in ctx.papeletas if q.status == "pendente" and q.escala_id == esc.id
                 for m in (q.solicitante_id, q.outro_id)}
    presos = [ctx.militar(m).nome for m in ids if m in pendentes]
    if presos:
        raise ValueError(f"{', '.join(presos)} tem papeleta pendente nesta escala: aprove, rejeite ou cancele a papeleta antes")


def _avisar_tf(ctx: Contexto, esc: Escala, ids, texto: str, agora) -> None:
    alvo = [u for m in ids for u in nt.usuarios_do_militar(ctx, m)]
    nt.notificar(ctx, alvo, "papeleta", texto, esc.id, agora)


def _dispensas_no_dia(ctx: Contexto, esc: Escala, mid: str, d: date) -> list[Ocorrencia]:
    return [o for o in ctx.ocorrencias if o.escala_id == esc.id and o.militar_id == mid and o.data == d]


def validar_troca_forcada(ctx: Contexto, esc: Escala, militar_x: str, data_x: date, militar_y: str, data_y: date):
    """Valida a troca forçada X(data_x) <-> Y(data_y). Se X (ou Y) estava DISPENSADO do serviço daquele dia (Disp
    lançado em Dispensa do serviço), a troca forçada substitui essa dispensa: ele não falta, troca de dia.
    Retorna (erros, avisos, dispensas que serão substituídas)."""
    from .papeletas import validar_troca
    dispensas = (_dispensas_no_dia(ctx, esc, militar_x, data_x) + _dispensas_no_dia(ctx, esc, militar_y, data_y))
    for oc in dispensas:
        ctx.ocorrencias.remove(oc)
    try:
        erros, avisos, _ = validar_troca(ctx, esc, militar_x, data_x, militar_y, data_y)
    finally:
        ctx.ocorrencias.extend(dispensas)
    if dispensas and not erros:
        avisos = avisos + ["a dispensa lançada para esse dia será substituída pela troca forçada"]
    return erros, avisos, dispensas


def lancar_troca_forcada(ctx: Contexto, usuario_id: str, escala_id: str, militar_x: str, data_x: date,
                         militar_y: str, data_y: date, motivo: str, agora: datetime | None = None) -> list[str]:
    """Troca forçada decidida pelo detalhista (ou auxiliar): `militar_x` deixa o serviço de `data_x` e dá o de `data_y`
    no lugar de `militar_y`, que passa a dar o de `data_x`. Vale na hora, sem papeleta, aceite, PIN ou antecedência;
    os dois dias ficam como SVÇ (TF) com o motivo na observação. Retorna avisos (ex.: descanso curto)."""
    esc = _exigir_escala(ctx, usuario_id, escala_id)
    _exigir_partes(ctx, usuario_id, esc, (militar_x, militar_y), motivo)
    erros, avisos, dispensas = validar_troca_forcada(ctx, esc, militar_x, data_x, militar_y, data_y)
    if erros:
        raise ValueError("; ".join(erros))
    for oc in dispensas:                              # a troca forçada substitui a dispensa daquele dia
        ctx.ocorrencias.remove(oc)
    agora = agora or datetime.now()
    nome = lambda m: ctx.militar(m).nome  # noqa: E731
    obs = f"Troca forçada ({nome(militar_x)} {data_x:%d/%m} ↔ {nome(militar_y)} {data_y:%d/%m}): {motivo.strip()}"
    grupo = "tf-" + uuid.uuid4().hex[:10]
    ctx.trocas += [Troca(data_x, esc.id, militar_x, militar_y, True, True, obs, "", True, grupo, usuario_id, agora),
                   Troca(data_y, esc.id, militar_y, militar_x, True, True, obs, "", True, grupo, usuario_id, agora)]
    _avisar_tf(ctx, esc, (militar_x, militar_y),
               f"Troca forçada em {esc.nome}: {nome(militar_x)} passa a dar o serviço de {data_y:%d/%m/%Y} e "
               f"{nome(militar_y)} o de {data_x:%d/%m/%Y}. Motivo: {motivo.strip()}", agora)
    return avisos


def grupo_devolucao(militar_id: str, data_origem: date) -> str:
    return f"{GRUPO_DEV}:{militar_id}:{data_origem.isoformat()}"


def devolucao_forcada(ctx: Contexto, escala_id: str, militar_id: str, data_origem: date) -> Troca | None:
    """A troca forçada que quitou a devolução (se houver)."""
    g = grupo_devolucao(militar_id, data_origem)
    return next((t for t in ctx.trocas if t.forcada and t.escala_id == escala_id and t.grupo.startswith(g)), None)


def lancar_devolucao_forcada(ctx: Contexto, usuario_id: str, escala_id: str, militar_id: str, data_origem: date,
                             colega_id: str, data_devolucao: date, motivo: str,
                             agora: datetime | None = None) -> list[str]:
    """Quem foi dispensado em `data_origem` devolve o serviço em `data_devolucao`, no lugar de `colega_id`, por decisão
    do detalhista (troca forçada: sem papeleta, aceite, PIN ou antecedência). A devolução fica quitada."""
    from .papeletas import validar_devolucao
    esc = _exigir_escala(ctx, usuario_id, escala_id)
    _exigir_partes(ctx, usuario_id, esc, (militar_id, colega_id), motivo)
    if devolucao_forcada(ctx, esc.id, militar_id, data_origem):
        raise ValueError("essa devolução já foi lançada")
    erros, avisos, _ = validar_devolucao(ctx, esc, militar_id, data_origem, colega_id, data_devolucao)
    if erros:
        raise ValueError("; ".join(erros))
    agora = agora or datetime.now()
    nome = lambda m: ctx.militar(m).nome  # noqa: E731
    obs = (f"Troca forçada: {nome(militar_id)} devolve o serviço de {data_origem:%d/%m} no lugar de "
           f"{nome(colega_id)}: {motivo.strip()}")
    grupo = grupo_devolucao(militar_id, data_origem) + ":" + uuid.uuid4().hex[:6]
    ctx.trocas.append(Troca(data_devolucao, esc.id, colega_id, militar_id, True, True, obs, "", True, grupo,
                            usuario_id, agora))
    _avisar_tf(ctx, esc, (militar_id, colega_id),
               f"Troca forçada em {esc.nome}: {nome(militar_id)} devolve o serviço de {data_origem:%d/%m/%Y} dando o "
               f"de {data_devolucao:%d/%m/%Y} no lugar de {nome(colega_id)}. Motivo: {motivo.strip()}", agora)
    return avisos


def troca_lancada(t: Troca) -> bool:
    """Linha de troca lançada pelo detalhista/auxiliar (troca forçada ou ajuste do dia), e não por papeleta."""
    return bool(t.grupo) and not t.papeleta_id


def trocas_lancadas(ctx: Contexto, escala_ids) -> list[list[Troca]]:
    """Trocas lançadas nas escalas (forçadas e ajustes do dia), agrupadas: cada grupo é uma troca (um número)."""
    alvo = set(escala_ids)
    grupos: dict[str, list[Troca]] = {}
    for t in ctx.trocas:
        if t.escala_id in alvo and (troca_lancada(t) or (t.forcada and not t.papeleta_id)):
            grupos.setdefault(t.grupo or str(id(t)), []).append(t)
    return list(grupos.values())


trocas_forcadas = trocas_lancadas                     # nome antigo


def numeros_das_trocas(ctx: Contexto, escala_id: str, ate: date) -> dict[str, str]:
    """grupo -> rótulo mostrado na escala ("TF 1", "T 2"...), para casar um ajuste novo com uma troca já lançada."""
    from .motor import gerar
    res = gerar(ctx, ate)
    out: dict[str, str] = {}
    for (_, eid), dia in res.dias.items():
        if eid != escala_id:
            continue
        for a in dia.alocacoes:
            if a.par and a.chave_par.startswith(f"{eid}|"):
                out.setdefault(a.chave_par.split("|", 1)[1], f"{a.origem.upper()} {a.par}")
    return out


def validar_substituicao(ctx: Contexto, esc: Escala, data: date, sai: str, entra: str) -> tuple[list[str], list[str]]:
    """Ajuste do dia: `entra` assume o lugar de `sai` (de serviço ou de retém) em `data`. Retorna (erros, avisos)."""
    from .motor import _achar, _descansado, _impedido, gerar
    erros: list[str] = []
    avisos: list[str] = []
    nome = lambda m: ctx.militar(m).nome  # noqa: E731
    if sai == entra:
        return ["escolha outro militar para entrar"], avisos
    if data < ctx.base_de(esc):
        return ["data anterior ao início da escala no sistema"], avisos
    res = gerar(ctx, data)
    if _achar(res, data, esc.id, sai) is None:
        erros.append(f"{nome(sai)} não está de serviço nem de retém em {data:%d/%m/%Y}")
    if not any(p.militar_id == entra and p.ativo(data) for p in esc.membros) or ctx.dispensado_na_escala(entra, esc):
        erros.append(f"{nome(entra)} não faz parte da escala em {data:%d/%m/%Y}")
    if _impedido(ctx, entra, data):
        erros.append(f"{nome(entra)} está impedido (férias, curso, dispensa, destaque etc.) em {data:%d/%m/%Y}")
    if any(a.militar_id == entra for a in res.alocacoes_do_dia(data)):
        erros.append(f"{nome(entra)} já está escalado em {data:%d/%m/%Y}")
    elif not _descansado(res, esc, entra, data):
        avisos.append(f"{nome(entra)} ficará com menos de {esc.folgas_minimas} folga(s) em torno de {data:%d/%m/%Y}")
    return erros, avisos


def lancar_substituicao(ctx: Contexto, usuario_id: str, escala_id: str, data: date, sai: str, entra: str,
                        forcada: bool, motivo: str, grupo: str = "", agora: datetime | None = None) -> list[str]:
    """Ajuste do dia pelo detalhista/auxiliar: `entra` assume o serviço (ou o retém) de `sai` em `data`, sem que `sai`
    precise dar outro dia em troca. Serve para registrar o que de fato aconteceu: troca por vontade própria já feita
    (T), troca forçada encadeada (TF), ajuste de retém, devolução. Vale na hora, sem papeleta, PIN ou antecedência.

    Com `grupo` de uma troca já lançada, o ajuste CASA com ela e leva o mesmo número (TF 1 ↔ TF 1); o tipo (TF ou T)
    passa a ser o dessa troca. Sem `grupo`, nasce uma troca nova. Retorna avisos."""
    esc = _exigir_escala(ctx, usuario_id, escala_id)
    _exigir_partes(ctx, usuario_id, esc, (sai, entra), motivo)
    if grupo:
        do_grupo = [t for t in ctx.trocas if t.escala_id == esc.id and t.grupo == grupo and troca_lancada(t)]
        if not do_grupo:
            raise ValueError("a troca escolhida para casar não existe mais; recarregue a página")
        forcada = do_grupo[0].forcada
    erros, avisos = validar_substituicao(ctx, esc, data, sai, entra)
    if erros:
        raise ValueError("; ".join(erros))
    agora = agora or datetime.now()
    nome = lambda m: ctx.militar(m).nome  # noqa: E731
    tipo = "Troca forçada" if forcada else "Troca por vontade própria"
    obs = f"{tipo} ({nome(sai)} → {nome(entra)} em {data:%d/%m}): {motivo.strip()}"
    ctx.trocas.append(Troca(data, esc.id, sai, entra, True, True, obs, "", forcada,
                            grupo or ("aj-" + uuid.uuid4().hex[:10]), usuario_id, agora))
    _avisar_tf(ctx, esc, (sai, entra), f"{tipo} em {esc.nome}, {data:%d/%m/%Y}: {nome(entra)} no lugar de "
                                       f"{nome(sai)}. Motivo: {motivo.strip()}", agora)
    return avisos


def lancar_evento(ctx: Contexto, usuario_id: str, ev: Evento, agora: datetime | None = None) -> None:
    esc = _exigir_escala(ctx, usuario_id, ev.escala_id)
    if esc.modo != "eventos":
        raise ValueError("esta escala não é do modo “Por evento”")
    ctx.eventos.append(_carimbo(ev, usuario_id, agora))


def _lista_do(ctx: Contexto, item) -> list:
    return {Impedimento: ctx.impedimentos, Ocorrencia: ctx.ocorrencias, Guarnecimento: ctx.guarnecimentos,
            Evento: ctx.eventos, DiaEspecial: ctx.dias_especiais, PeriodoRoxa: ctx.roxas}[type(item)]


def remover(ctx: Contexto, usuario_id: str, item) -> None:
    """Remove um lançamento, com as mesmas regras de quem pode lançá-lo (e nunca o que é dele mesmo)."""
    if isinstance(item, Troca):                       # troca lançada: sai o grupo inteiro e a escala volta ao normal
        if not pode_remover(ctx, usuario_id, item):
            raise PermissaoNegada("você não pode remover esta troca")
        ctx.trocas = [t for t in ctx.trocas if not (t is item or (item.grupo and not t.papeleta_id
                                                                   and t.escala_id == item.escala_id
                                                                   and t.grupo == item.grupo))]
        return
    if isinstance(item, Impedimento):
        _exigir_militar(ctx, usuario_id, item.militar_id)
    elif isinstance(item, Ocorrencia):
        _exigir_escala(ctx, usuario_id, item.escala_id)
        if item.militar_id == _meu_militar(ctx, usuario_id):
            raise PermissaoNegada(PROPRIO)
    elif isinstance(item, (Guarnecimento, Evento)):
        _exigir_escala(ctx, usuario_id, item.escala_id)
    elif isinstance(item, PeriodoRoxa):
        _exigir_roxo(ctx, usuario_id, item)
    else:
        _exigir_dia(ctx, usuario_id, item)
    _lista_do(ctx, item).remove(item)


_LANCAR = {Impedimento: "lancar_impedimento", Ocorrencia: "lancar_dispensa_no_dia", Guarnecimento: "lancar_guarnecimento",
           Evento: "lancar_evento", DiaEspecial: "lancar_dia_especial", PeriodoRoxa: "lancar_periodo_roxo"}


def editar_lancamento(ctx: Contexto, usuario_id: str, antigo, novo, agora: datetime | None = None) -> None:
    """Troca um lançamento por outra versão dele (mesmo tipo), com as regras de quem lança E de quem remove: é preciso
    poder mexer no lançamento antigo e no novo. Tudo ou nada: se o novo for recusado, o antigo continua como estava.
    Mantém quem lançou e quando, e registra quem alterou e quando."""
    if type(novo) is not type(antigo) or type(antigo) not in _LANCAR:
        raise ValueError("só é possível editar mantendo o mesmo tipo de lançamento")
    lista = _lista_do(ctx, antigo)
    pos = next((i for i, x in enumerate(lista) if x is antigo), None)
    if pos is None:
        raise ValueError("esse lançamento não existe mais; recarregue a página")
    if not pode_remover(ctx, usuario_id, antigo):
        raise PermissaoNegada("você não pode alterar este lançamento")
    antes = list(lista)
    lista.pop(pos)
    try:
        globals()[_LANCAR[type(antigo)]](ctx, usuario_id, novo, agora)
    except Exception:
        lista[:] = antes
        raise
    atual = next((i for i, x in enumerate(lista) if x is novo), None)       # volta para o mesmo lugar da lista
    if atual is not None:
        lista.pop(atual)
    lista.insert(min(pos, len(lista)), novo)
    novo.criado_por, novo.criado_em = antigo.criado_por or novo.criado_por, antigo.criado_em or novo.criado_em
    novo.alterado_por, novo.alterado_em = usuario_id, agora or datetime.now()


def pode_remover(ctx: Contexto, usuario_id: str, item) -> bool:
    try:
        if isinstance(item, Troca):
            if item.papeleta_id:
                return False                          # troca por papeleta: desfaz-se pela papeleta
            _exigir_escala(ctx, usuario_id, item.escala_id)
            eu = _meu_militar(ctx, usuario_id)
            return not eu or eu not in (item.saindo, item.entrando)
        if isinstance(item, Impedimento):
            _exigir_militar(ctx, usuario_id, item.militar_id)
        elif isinstance(item, Ocorrencia):
            _exigir_escala(ctx, usuario_id, item.escala_id)
            return item.militar_id != _meu_militar(ctx, usuario_id)
        elif isinstance(item, (Guarnecimento, Evento)):
            _exigir_escala(ctx, usuario_id, item.escala_id)
        elif isinstance(item, PeriodoRoxa):
            _exigir_roxo(ctx, usuario_id, item)
        else:
            _exigir_dia(ctx, usuario_id, item)
        return True
    except PermissaoNegada:
        return False
