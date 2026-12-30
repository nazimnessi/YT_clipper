import path from 'path';
import react from '@vitejs/plugin-react';
import { defineConfig, loadEnv } from 'vite';

// Public, client-safe Supabase credentials. The publishable/anon key is
// designed to ship in frontend code; the secret/service-role key must never
// be added here or anywhere in the frontend.
const FALLBACK_ENV: Record<string, string> = {
  VITE_SUPABASE_URL: 'https://tjgnvozitcveygallbmn.supabase.co',
  VITE_SUPABASE_ANON_KEY: 'sb_publishable_XaQBqbpZFzKYYVOQZr_pXw_YxSEezNn',
};

export default defineConfig(({ mode }) => {
  const env = { ...FALLBACK_ENV, ...loadEnv(mode, process.cwd()) };

  return {
    plugins: [react()],
    resolve: {
      alias: {
        '@': path.resolve(__dirname, './src'),
      },
    },
    optimizeDeps: {
      exclude: ['lucide-react'],
    },
    define: {
      'import.meta.env.VITE_SUPABASE_URL': JSON.stringify(env.VITE_SUPABASE_URL),
      'import.meta.env.VITE_SUPABASE_ANON_KEY': JSON.stringify(env.VITE_SUPABASE_ANON_KEY),
    },
  };
});
