# Executive Summary: AI Knowledge Assistant and Workflow Agent

## Problem and approach

Employees in HR, IT and Operations ask the same policy questions and raise routine requests by hand. I built a web assistant that answers policy questions from the company's own documents with citations, and that prepares leave requests, support tickets and email drafts through a small set of controlled tools. The guiding rule was that the language model proposes and the code decides: the model never touches the database, and nothing is written until the employee confirms.

## Architecture and technology

The frontend is React with TypeScript. The backend is FastAPI on Python, with SQLite for employee data, chat history, pending actions and tool logs, and Chroma as the vector store. Claude Opus 5.5 handles language understanding, tool selection and answers. Embeddings come from all-MiniLM-L6-v2 running locally, because Claude has no embeddings endpoint and a local model needs no second key. Everything except the model call runs on a laptop without Docker, so a reviewer can start it with two commands.

## RAG design

Documents (PDF, DOCX, TXT, Markdown) are parsed, cleaned and split on headings first, then packed into chunks of 800 characters with 150 overlap. A chunk never crosses a heading or a page, so each has one exact section to cite. Retrieval takes 12 vector candidates, re-ranks them with a keyword-overlap score and returns the top 4 above a score floor. The floor was tuned on test questions so that in-scope questions pass and out-of-scope ones return nothing, which lets the agent say "not covered" instead of guessing. Re-uploading a file replaces its chunks without a restart.

## Agent and tool design

Seven tools exist. Five read data or draft text; two create records. Every input is validated by a typed schema and by business rules such as working days, available balance and overlapping dates. No tool accepts an employee id; the server supplies the signed-in user, so one employee's data cannot be requested for another. The two write tools only store a pending action. The interface shows a Confirm or Cancel card, and a separate endpoint re-validates and inserts the row. Every call is logged with input, output, status and duration and shown in the Admin view.

## Reliability and safety

Leave balances and counts are computed in SQL, never by the model. Model, database and vector-store failures become clear messages. Retrieved text is marked as untrusted, but the real defence against prompt injection is structural: there is no approve tool and every write needs confirmation.

## Test results

The backend suite has 191 automated tests covering sanity, chunking, retrieval quality with real embeddings, validation, confirmation workflows, security and agent behaviour. One test scripts a model that obeys the malicious document and proves it still cannot write or approve anything. Nine further tests run the demo scenarios against the real model.

## Challenges

Pure vector search ranked a travel section first for a leave carry-forward question; adding the keyword term fixed it. PDF text has no heading markup, so I added a conservative heading detector. Confirming two valid proposals could overspend a balance, so validation runs again inside the confirm transaction.

## Limitations and next steps

Sign-in is demo-grade, there is no manager approval screen, scanned PDFs are unsupported and public holidays are not counted. With more time I would add single sign-on, an approval workflow, a cross-encoder re-ranker, background ingestion and Postgres with pgvector.
