"""Tabelas do banco: `vagas` (tudo o que já foi visto) e `envios` (o que já foi mandado)."""

from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from buscador.banco import Base, DataUTC

MODALIDADES = ("remoto", "hibrido", "presencial", "nao_informado")
# Status de candidatura (Etapa 17), marcado pelos botões do Telegram.
STATUS = ("nova", "vista", "candidatada", "descartada")


class VagaDB(Base):
    __tablename__ = "vagas"
    __table_args__ = (
        # A lista de modalidades também vale no banco, não só no Pydantic: um INSERT
        # feito por fora (SQL no Supabase, script) não consegue gravar "semi-remoto".
        CheckConstraint(
            "modalidade IN (" + ", ".join(f"'{m}'" for m in MODALIDADES) + ")",
            name="ck_vagas_modalidade",
        ),
        CheckConstraint(
            "status IN (" + ", ".join(f"'{s}'" for s in STATUS) + ")",
            name="ck_vagas_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Impressão digital da vaga (empresa + título normalizados), calculada na Etapa 8.
    # É a consulta mais frequente: "já vi esta vaga?". O UNIQUE cria o índice.
    id_hash: Mapped[str] = mapped_column(String(64), unique=True)
    titulo: Mapped[str] = mapped_column(Text)
    empresa: Mapped[str] = mapped_column(Text)
    link: Mapped[str] = mapped_column(Text)
    fonte: Mapped[str] = mapped_column(String(100))
    modalidade: Mapped[str] = mapped_column(String(20))
    cidade: Mapped[str | None] = mapped_column(Text)
    uf: Mapped[str | None] = mapped_column(String(2))
    local: Mapped[str] = mapped_column(Text, default="")
    descricao: Mapped[str] = mapped_column(Text, default="")
    publicada_em: Mapped[datetime | None] = mapped_column(DataUTC)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    coletada_em: Mapped[datetime] = mapped_column(DataUTC, server_default=func.now())
    status: Mapped[str] = mapped_column(String(20), server_default="nova")
    status_em: Mapped[datetime | None] = mapped_column(DataUTC)  # quando o status mudou

    envios: Mapped[list["Envio"]] = relationship(
        back_populates="vaga", cascade="all, delete-orphan", passive_deletes=True
    )


class Envio(Base):
    __tablename__ = "envios"
    # A mesma vaga não é mandada duas vezes pelo mesmo canal. Também serve de índice
    # para "quais vagas ainda não foram enviadas" (começa por vaga_id).
    __table_args__ = (UniqueConstraint("vaga_id", "canal", name="uq_envios_vaga_canal"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    vaga_id: Mapped[int] = mapped_column(ForeignKey("vagas.id", ondelete="CASCADE"))
    canal: Mapped[str] = mapped_column(String(20))  # "telegram" (Etapa 12)
    enviada_em: Mapped[datetime] = mapped_column(DataUTC, server_default=func.now())

    vaga: Mapped[VagaDB] = relationship(back_populates="envios")


class RespostaBot(Base):
    """Resposta pronta de cada comando do bot ("/remoto", "/itajai"...).

    O Python monta o texto (filtros + nota) na execução diária e guarda aqui; a função
    do Supabase que recebe as mensagens do Telegram só lê e devolve. Assim a lógica
    dos filtros existe num lugar só, e a resposta é imediata.
    """

    __tablename__ = "respostas_bot"

    comando: Mapped[str] = mapped_column(String(50), primary_key=True)
    texto: Mapped[str] = mapped_column(Text)
    atualizada_em: Mapped[datetime] = mapped_column(DataUTC, server_default=func.now())
