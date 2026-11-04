import React, { Component } from 'react';
import type { ReactNode } from 'react';
import { Card, CardContent, CardHeader, CardTitle } from '@databricks/appkit-ui/react';
import { errorDetails } from './error-details';

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  error: Error | null;
  errorInfo: React.ErrorInfo | null;
}

export class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = {
      hasError: false,
      error: null,
      errorInfo: null,
    };
  }

  static getDerivedStateFromError(error: Error): Partial<State> {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo) {
    // Full detail still goes to the server/browser console for operators.
    console.error('ErrorBoundary caught an error:', error);
    console.error('Error details:', errorInfo);
    this.setState({
      error,
      errorInfo,
    });
  }

  render() {
    if (this.state.hasError) {
      const details = errorDetails(this.state.error, this.state.errorInfo, import.meta.env.DEV);
      return (
        <div className="min-h-screen bg-background p-4">
          <Card className="max-w-2xl mx-auto mt-8">
            <CardHeader>
              <CardTitle className="text-destructive">Application Error</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="space-y-4">
                <p className="text-sm text-muted-foreground">
                  Something went wrong while rendering this page. Please reload, and contact your
                  administrator if the problem persists.
                </p>
                {details && (
                  <>
                    <div>
                      <h3 className="font-semibold mb-2">Error Message:</h3>
                      <pre className="bg-muted p-3 rounded text-sm overflow-auto">
                        {details.message}
                      </pre>
                    </div>
                    {details.componentStack && (
                      <div>
                        <h3 className="font-semibold mb-2">Component Stack:</h3>
                        <pre className="bg-muted p-3 rounded text-sm overflow-auto">
                          {details.componentStack}
                        </pre>
                      </div>
                    )}
                    {details.stack && (
                      <div>
                        <h3 className="font-semibold mb-2">Stack Trace:</h3>
                        <pre className="bg-muted p-3 rounded text-sm overflow-auto max-h-96">
                          {details.stack}
                        </pre>
                      </div>
                    )}
                  </>
                )}
              </div>
            </CardContent>
          </Card>
        </div>
      );
    }

    return this.props.children;
  }
}
