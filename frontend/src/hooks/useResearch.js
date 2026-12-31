import { useContext } from 'react';
import { ResearchContext } from '../context/researchContextInstance.js';

export default function useResearch() {
  const context = useContext(ResearchContext);
  if (!context) {
    throw new Error('useResearch must be used within a ResearchProvider');
  }
  return context;
}
