import type { Metadata, Viewport } from 'next'
import { Bricolage_Grotesque, Poppins } from 'next/font/google'
import { GeistMono } from 'geist/font/mono'
import { GeistSans } from 'geist/font/sans'
import { ThemeProvider } from 'next-themes'
import './globals.css'

// Page headings (`font-heading`). Downloaded at build time and served by the app.
// Everything else (`font-sans`). Only the weights the app uses: normal, medium, semibold, bold.
const poppins = Poppins({ subsets: ['latin'], weight: ['400', '500', '600', '700'], variable: '--font-poppins' })
const bricolage = Bricolage_Grotesque({ subsets: ['latin'], weight: '800', variable: '--font-bricolage' })

export const metadata: Metadata = {
  title: { default: 'Agentic AI Automation', template: '%s · Agentic AI Automation' },
  description: 'Requirements, test cases, and test runs with AI agents',
  icons: {
    icon: [
      {
        url: '/icon-light-32x32.png',
        media: '(prefers-color-scheme: light)',
      },
      {
        url: '/icon-dark-32x32.png',
        media: '(prefers-color-scheme: dark)',
      },
      {
        url: '/icon.svg',
        type: 'image/svg+xml',
      },
    ],
    apple: '/apple-icon.png',
  },
}

export const viewport: Viewport = {
  colorScheme: 'light dark',
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: 'white' },
    { media: '(prefers-color-scheme: dark)', color: 'black' },
  ],
}

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode
}>) {
  return (
    // The theme script sets the class before React starts, so the two differ.
    <html lang="en" className={`${GeistSans.variable} ${GeistMono.variable} ${bricolage.variable} ${poppins.variable}`} suppressHydrationWarning>
      <body className="antialiased">
        <ThemeProvider attribute="class" themes={['light', 'dark', 'midnight']} defaultTheme="dark" enableSystem={false} disableTransitionOnChange>
          {children}
        </ThemeProvider>
      </body>
    </html>
  )
}
