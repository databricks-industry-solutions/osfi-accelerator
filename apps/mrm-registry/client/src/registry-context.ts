import { createContext, useContext } from 'react';
import type { RegistryConfig } from './registry-params';

export const RegistryConfigContext = createContext<RegistryConfig | null>(null);

export const useRegistryConfig = () => useContext(RegistryConfigContext);
