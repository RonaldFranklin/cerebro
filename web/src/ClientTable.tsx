/** The intranet edition's clients and their recent use: every one holds the same token, so only the use differs. */
import { Activity, LastUsed, type Token } from "./TokenTable";

export function ClientTable({clients, checkedAt}: {clients: Token[]; checkedAt: string}) {
  const unavailable = clients.some(client => !client.usage_known);
  return <section className="health-tokens" aria-labelledby="clients-title">
    <h2 id="clients-title">Clients</h2>
    {unavailable ? <p>Client activity is unavailable.</p>
      : !clients.length ? <p>No client has connected yet.</p>
      : <div className="token-scroll" tabIndex={0} role="group" aria-label="Clients table">
        <table aria-label="Clients">
          <thead><tr><th scope="col">Client</th><th scope="col">Last used</th><th scope="col">Activity · 24 h</th></tr></thead>
          <tbody>{clients.map(client => <tr key={client.client}>
            <th scope="row" translate="no">{client.client}</th>
            <td><LastUsed token={client} checkedAt={checkedAt}/></td>
            <td><Activity counts={client.activity}/></td>
          </tr>)}</tbody>
        </table>
      </div>}
  </section>;
}
