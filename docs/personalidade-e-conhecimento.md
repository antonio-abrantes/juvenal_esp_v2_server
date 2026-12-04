# Personalidade e conhecimento cadastrado

Abra **Personalidade** no painel do Juvenal Server, em `/personalidade`. Para acessar os editores, entre com o usuário e a senha configurados em `PANEL_USERNAME` e `PANEL_PASSWORD` no `.env` do servidor. Se acabou de preencher essas variáveis, reinicie o servidor para aplicá-las.

## Personalizar o jeito de conversar

Preencha os campos em **Jeito de conversar** e clique em **Salvar personalidade**. Os ajustes passam a valer na próxima fala.

| Campo | Exemplo de preenchimento |
| --- | --- |
| Tom | Calmo, direto e bem-humorado. |
| Comportamento | Comece pela resposta principal. Se faltar informação, faça uma pergunta curta. |
| Preferências de resposta | Use exemplos de eletrônica ou programação quando ajudarem a explicar um conceito. |

Campos vazios seguem o prompt base do servidor. **Restaurar padrão** volta ao prompt base e mantém os fatos cadastrados. O painel indica quando há ajustes ativos.

## Cadastrar um fato

1. Em **Conhecimento cadastrado**, clique em **Novo fato**.
2. Escreva uma **chave** curta e específica. Ela identifica o fato e recebe a maior prioridade quando aparece inteira na pergunta.
3. No **detalhe**, escreva a informação em uma frase clara. Cadastre um assunto por fato.
4. Em **Tags**, digite termos separados por vírgula. Inclua nomes, sinônimos e expressões que você costuma usar ao falar.
5. Marque **Disponível para a conversa** e clique em **Salvar fato**.

O cadastro aceita até 100 fatos. Cada chave pode ter até 80 caracteres, cada detalhe até 400 e cada fato até seis tags de 32 caracteres. As chaves são únicas, inclusive quando só mudam maiúsculas ou acentos.

## Exemplos completos

Os dados abaixo são fictícios. Copie cada valor para o campo correspondente e mantenha o fato ativo.

| Chave | Detalhe | Tags | Pergunta para experimentar |
| --- | --- | --- | --- |
| Hobby favorito | Meu hobby favorito é jardinagem. Gosto de cultivar suculentas. | hobby, passatempo, tempo livre, jardinagem, suculentas | O que gosto de fazer no tempo livre? |
| Aniversário de Clara | Clara é minha irmã. Ela faz aniversário em 12 de maio. | Clara, irmã, aniversário, data de nascimento | Quando é o aniversário de Clara? |
| Preferência de café | Prefiro café sem açúcar. | café, bebida, açúcar | Como eu prefiro tomar café? |
| Escritório de casa | Em casa, eu chamo o segundo quarto de escritório. | escritório, segundo quarto, quarto de trabalho | Qual cômodo da casa eu chamo de escritório? |

## Como os fatos chegam à conversa

O servidor compara as palavras da pergunta com os fatos ativos, ignorando maiúsculas e acentos. Uma chave completa tem prioridade, seguida de tags completas e de palavras compartilhadas com a chave ou as tags. O detalhe também conta, com peso menor, quando duas ou mais palavras relevantes coincidem. Uma pergunta curta com referência a alguém ou a algo já mencionado pode aproveitar a pergunta anterior.

O servidor seleciona até quatro fatos, com um limite de 2 KiB para o conjunto. A chave e o detalhe selecionados seguem junto com a pergunta para o provedor de IA configurado. Inclua apenas informações que você pode compartilhar com esse provedor. As tags servem para encontrar o fato. Os fatos fornecem contexto para a resposta, e as permissões das automações continuam sendo definidas pela configuração do servidor.

O campo **Buscar por chave, detalhe ou tag** serve para encontrar registros no painel, inclusive os desativados. Use **Editar** para corrigir um fato, **Desativar** para retirá-lo das próximas seleções ou **Excluir** para removê-lo do cadastro. Respostas anteriores podem continuar no contexto da conversa. Para conferir uma edição pelo painel, use **Limpar conversa** em **Ao Vivo** antes de repetir a pergunta.

Os ajustes ficam persistidos em `JUVENAL_DATA_DIR/conversation_profile.local.json`. Edite o cadastro pelo painel para manter as alterações sincronizadas.
