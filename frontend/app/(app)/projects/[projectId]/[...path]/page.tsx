import { notFound } from 'next/navigation';

// Every project view has moved (spec 0014, task 13), so any other address is not found, inside the shell.
export default function UnknownProjectPage(): never {
  notFound();
}
