import { api } from '../../api';
import { KeyedConnection } from './shared';

export function Immich() {
  return (
    <KeyedConnection
      id="connection-immich"
      title="Immich"
      hint="Optional — lets Pictures link Immich albums and the TVs show its On this day memories."
      keyHint="Immich → Account settings → API keys."
      placeholder="http://immich.local:2283"
      consequence="Linked Immich albums stop showing on the screens until Immich is connected again."
      load={api.getImmich}
      save={api.saveImmich}
      forgetIt={api.forgetImmich}
      connectedText={(result) => `Connected. ${Number(result.albums ?? 0)} albums in Immich.`}
    />
  );
}
