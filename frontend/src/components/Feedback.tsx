import { Alert, Button } from 'antd';
import { errorText } from '../api/client';
export function Failure({error,retry}:{error:unknown;retry?:()=>void}) {
  return <Alert type="error" showIcon message={errorText(error)} action={retry && <Button onClick={retry}>重试</Button>}/>;
}
