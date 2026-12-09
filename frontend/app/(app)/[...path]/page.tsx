import { notFound } from 'next/navigation';

// Every view has moved (spec 0014, task 13), so any other address is not found, inside the shell.
export default function UnknownPage(): never {
  notFound();
}
